# Feedback-processor

Essa aplicação é responsável por extrair, estruturar e enviar para uma API os dados CSV do feeback de funcionários. Primeiramente ela busca o arquivo localmente. Caso não exista, é feito o download da fonte (s3).

## Como executar?

Para executar basta configurar o arquivo .env, instalar os requisitor com `pip install -r requirements.txt` e rodar o comando `python3 main.py`. Para facilitar, o dataset está disponivel no projeto e as variáveis de ambiente podem ser as mesmas do arquivo `.env.example`.

## Como a IA foi usada no projeto?
A IA foi usada para diminuir tarefas repetitivas com o Copilot.