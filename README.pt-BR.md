# Feedback processor

[English](README.md) | **Português (Brasil)**

Valida arquivos CSV de feedbacks e importa os dados no `pin-api` atual usando
lotes autenticados e idempotentes com checkpoints persistentes. Requer Python
3.11+ e Linux/macOS (locks de processo POSIX).

## Evidências de engenharia

Comece pela [arquitetura e garantias](docs/architecture.md) e reproduza a
[demonstração de recuperação e verificações de qualidade](docs/DEVELOPMENT.md).
Os documentos técnicos complementares estão em inglês.

- GitHub Actions: lint, formatação, tipagem incremental, testes em Python 3.11/3.12 e cobertura mínima de 80%.
- Integração com PostgreSQL real e commit fixo do `pin-api`: queda após commit remoto, retomada com a chave original e conferência dos registros persistidos.
- [Metodologia de benchmark](docs/benchmark.md): envio individual, lotes e comparação experimental com concorrência limitada; resultados brutos gerados localmente.
- [Decisões de arquitetura](docs/adr/0001-bounded-batches.md) registram alternativas e limitações.

```sh
make setup
make check
make test
# Prepare antes o ambiente do pin-api; consulte as instruções de desenvolvimento.
make integration
make benchmark
make lab-down
```


[Guia de recuperação operacional](docs/operations.md) (em inglês).

## Configuração

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Configure o `.env`:

| Variável | Finalidade / padrão |
| --- | --- |
| `PIN_API_URL` | Origem da API, como `http://localhost:5001`, sem `/api/v1` |
| `PIN_API_USERNAME` / `PIN_API_PASSWORD` | Credenciais de uma conta `admin` ativa |
| `BATCH_SIZE` | Itens por transação, de 1 a 100; padrão 100 |
| `HTTP_MAX_ATTEMPTS` | Tentativas por operação HTTP, de 1 a 10; padrão 4 |
| `PROCESSOR_USER_AGENT` | Padrão `feedback-processor/2.0` |
| `PROCESSOR_STATE_DIR` | Diretório privado do estado local; padrão `.processor-state` |
| `S3_SOURCE` | URL opcional `s3://bucket/key` ou HTTP(S) para download |

A variável antiga `PIN_API_HOST=http://localhost:5001/api/v1` continua aceita
quando `PIN_API_URL` não está definida. O login usa `/auth/token` na origem da API.
Não versione credenciais reais. Use HTTPS fora do ambiente local e dados fictícios
nas demonstrações públicas. O S3 usa a cadeia padrão de credenciais do boto3.

Prepare o `pin-api` separadamente: aplique as migrations até `0004`, configure o
segredo JWT e crie a conta com `python -m app.create_user --username importer --role admin`
no ambiente daquele projeto. O processor não importa código do repositório da API
em produção.

## Execução

```bash
python main.py import --file data.csv
```

Sem `--file`, procura `./data.csv` e, se ausente, baixa `S3_SOURCE`. Outros CSVs
não são selecionados automaticamente. Downloads usam arquivo temporário e só
substituem o destino após a conclusão.

O CSV deve ser UTF-8, com separador `;` (BOM é aceito), usando as colunas em
português do `data.csv` fornecido:

- Colunas e valores obrigatórios são validados com Pydantic.
- Datas `DD/MM/YYYY` são convertidas para ISO; `YYYY-MM-DD` também é aceito.
- Notas devem conter inteiros; frações, booleanos e `NaN` não são convertidos.
- Opcionais vazios viram `null`; telefones permanecem texto.
- `id` nunca é enviado. `cargo`, `funcao` e outras colunas não mapeadas são ignoradas.
  Colunas opcionais ausentes, como `celular`, resultam em `null`.
- Cabeçalhos ausentes/duplicados, linhas malformadas, e-mails e datas inválidos
  interrompem a importação, com linha e campo/tipo do erro, sem expor valores.

Uma cópia temporária privada congela a fonte durante o cálculo do hash e a
validação. Lotes normalizados, linhas da fonte e chaves são persistidos em SQLite
**antes de qualquer chamada à API**. Dados inválidos desfazem a preparação e não
geram gravações remotas. Os payloads são preparados e enviados em lotes limitados;
é necessário espaço em disco para a cópia temporária e o estado persistente.
Os lotes seguem sequencialmente para `/api/v1/feedback/batch`. O dataset tem 500
registros: são cinco chamadas de criação no tamanho padrão, além do login.

## Autenticação e retries

Um cliente HTTPX compartilhado reutiliza conexões. O token fica em memória e é
renovado 30 segundos antes da expiração informada. Um `401` permite uma única
reautenticação dentro do limite de tentativas. `403`, `409` e `422` não são repetidos.

Falhas de rede, timeouts, `429`, `500`, `502`, `503` e `504` têm retries limitados,
com backoff exponencial e jitter. `Retry-After` aceita segundos e data HTTP.
Se a espera superar o orçamento restante, a operação para, sem repetir antes do
prazo. Cada operação HTTP permite quatro tentativas por padrão e uma janela de
90 segundos para agendar retries, com timeouts de conexão/leitura de 5/30 segundos,
limitados ao tempo restante. São timeouts de inatividade de rede, não um prazo
absoluto para toda a execução; o login tem seu próprio orçamento.

Cada lote recebe uma chave uma única vez. A chave e o payload serializado são
preservados em retries e reautenticação. Quantidade, índices e UUIDs da resposta
são verificados antes de considerar o lote confirmado.

## Importações persistentes e retomada

```bash
python main.py import --file data.csv
python main.py list
python main.py status <import-id>
python main.py resume <import-id>
```

A chamada antiga `python main.py --file data.csv` continua válida. Para outro
diretório de estado, use a opção global antes do comando:

```bash
python main.py --state-dir /caminho/privado/import-state resume <import-id>
```

O ID é exibido assim que a preparação termina. O SQLite guarda SHA-256 da fonte,
versão do mapeamento, operação, tamanho original dos lotes, payloads normalizados,
linhas, chaves, tentativas de despacho, instante da primeira tentativa, IDs
retornados e histórico de transições. Cada transição usa commit com
`synchronous=FULL`. Senhas e JWTs nunca são armazenados.

Antes do envio, o lote recebe o estado persistente `sending`. Se o processo cair
após o commit remoto e antes da confirmação local, a retomada repete o mesmo
payload com a mesma chave. Lotes confirmados são ignorados. Alterar `BATCH_SIZE`
ou editar/excluir o CSV original não muda uma importação existente: a retomada
não refaz o mapeamento. Checksums detectam corrupção acidental dos payloads.

Um lock impede duas execuções simultâneas da mesma importação na mesma máquina.
O sistema operacional libera o lock quando o processo termina, inclusive em queda.
Importações diferentes podem executar simultaneamente. Use sistema de arquivos
local, não um diretório compartilhado/em rede. SQLite não é uma fila distribuída.

A retomada exige a mesma origem da API e username, além de conferir o UUID real
do usuário no token emitido pela API configurada. Recriar a conta com o mesmo
username não permite repetir operações no escopo de outro usuário. A API continua
responsável por verificar tokens e permissões. A mesma URL precisa continuar
apontando para o mesmo banco: restauração/reset do servidor pode invalidar as
garantias de replay mesmo sem alteração da URL.

Reimportar bytes idênticos para a mesma API e username é bloqueado, indicando o
ID existente. Use `resume`. O argumento explícito `import --file data.csv
--new-import` permite uma nova importação intencional, que pode gerar duplicatas.
Isso não é deduplicação de negócio: arquivos editados, contas diferentes ou perda
do estado local podem permitir outra importação.

## Estados, expiração e reconciliação

| Estado | Significado / retomada |
| --- | --- |
| `pending` | Nunca enviado; pode ser enviado mesmo após preparação antiga |
| `sending` | Despacho iniciado; uma queda pode ter deixado resultado desconhecido |
| `unknown` | Falha ou resposta ambígua; repetir com a chave original |
| `confirmed` | Resposta validada e salva; ignorar na retomada |
| `rejected` | HTTP 409/422; parar e investigar contrato/chave |
| `blocked` | Janela expirada, relógio voltou ou checksum divergente |
| `reconciled` | Operador registrou sucesso remoto verificado; ignorar |

As chaves da API duram 24 horas. Para um lote tentado e não resolvido, o replay
automático para **23 horas e 55 minutos após o primeiro despacho local**, com
margem de cinco minutos. Retries não renovam esse instante. Cada tentativa HTTP
também confere o prazo. Mantenha o relógio sincronizado: é uma proteção conservadora
do cliente, não uma garantia de processamento exatamente uma vez oferecida pelo servidor.

Lotes bloqueados/rejeitados não são reenviados automaticamente. Se uma inspeção
independente da API/banco comprovar que o lote inteiro foi criado, salve a resposta
com os IDs ordenados (`data` com `index`/`id` e `meta.created`) e registre a evidência:

```bash
python main.py reconcile <import-id> --batch 2 \
  --response-file resposta-verificada.json --note "IDs conferidos no banco da API"
python main.py resume <import-id>
```

Esse comando valida formato/quantidade e registra uma **declaração do operador**
com uma nota; não consulta a API para verificar os IDs e não envia feedbacks.
Use apenas com todos os itens confirmados independentemente. Não existe opção
para forçar retry de lote ambíguo expirado. Se não for possível comprovar ausência
remota, mantenha o lote pendente de resolução. Uma fonte corrigida deve conter
apenas registros que realmente precisam de nova importação, sem repetir os já confirmados.

Cada lote é atômico; **o arquivo inteiro não é**. Lotes anteriores permanecem
gravados se um posterior falhar. A execução para no primeiro erro remoto.
Não confirmado não significa rejeitado. Retomar uma importação concluída não
faz chamadas à API e não exige credenciais.

## Relatórios e proteção do estado

Importação/retomada concluída retorna `0`; falha ou execução incompleta retorna `1`.
Argumentos inválidos usam `2`; Ctrl-C retorna `130`. `status`, `list` e reconciliação
bem-sucedida retornam `0` mesmo com trabalho restante. Relatórios JSON incluem ID,
totais, estados, chaves, linhas, tentativas, timestamps, erros e IDs confirmados.
Índices inválidos da API são mapeados para linhas do CSV. As tentativas contam
despachos de lote, não retries HTTP internos. `status` e `list` não autenticam nem enviam dados.

O estado contém payloads de funcionários e deve ser protegido. Diretórios novos
usam modo `700` e bancos `600`; um diretório existente também precisa ser privado.
`.processor-state/` está no gitignore; caminhos personalizados também devem ficar
fora do controle de versão. Não há exclusão automática: perder o estado elimina
retomada e detecção de arquivos repetidos. Pare os escritores antes de copiar o
diretório inteiro para backup ou use a API de backup do SQLite; não copie apenas
o arquivo principal com WAL ativo. Relatórios não incluem senhas, tokens ou
valores dos payloads; evite dados sensíveis nas notas de reconciliação.

## Testes

```bash
python -m unittest discover -s tests -v
```

Os testes usam transportes simulados do HTTPX, sem AWS, credenciais da API ou
PostgreSQL. Para validar também os 500 registros normalizados contra o `pin-api`
local, use seu interpretador em um subprocesso separado:

```bash
PIN_API_PYTHON=../pin-api/.venv/bin/python \
  python -m unittest tests.test_pin_api_contract -v
```

Use `PIN_API_ROOT` se a API estiver em outro diretório. A suíte cobre mapeamento,
validação, limites de lotes, resumos de falha, renovação de token, retries,
preservação da chave, validação da resposta, download interrompido, retomada
persistente, locks, identidade, expiração, corrupção e reconciliação.

## Uso de IA

Copilot foi usado em tarefas repetitivas. Codex auxiliou na compatibilidade com a
API, validação, lotes, retries, testes e documentação.
