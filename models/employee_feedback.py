import re
from datetime import datetime

from models.payload import FeedbackCreate

# Source columns that are intentionally ignored: cargo, funcao, id.
COLUMN_MAP = {
    "name": "nome",
    "email": "email",
    "phone_number": "celular",
    "corporate_email": "email_corporativo",
    "department": "area",
    "location": "localidade",
    "company_tenure": "tempo_de_empresa",
    "gender": "genero",
    "generation": "geracao",
    "l0_company": "n0_empresa",
    "l1_directorate": "n1_diretoria",
    "l2_management": "n2_gerencia",
    "l3_coordination": "n3_coordenacao",
    "l4_area": "n4_area",
    "response_date": "Data da Resposta",
    "interest_in_position": "Interesse no Cargo",
    "interest_in_position_comments": "Comentários - Interesse no Cargo",
    "contribution": "Contribuição",
    "contribution_comments": "Comentários - Contribuição",
    "learning_and_development": "Aprendizado e Desenvolvimento",
    "learning_and_development_comments": "Comentários - Aprendizado e Desenvolvimento",
    "feedback": "Feedback",
    "feedback_comments": "Comentários - Feedback",
    "manager_interaction": "Interação com Gestor",
    "manager_interaction_comments": "Comentários - Interação com Gestor",
    "opportunity_clarity": "Clareza sobre Possibilidades de Carreira",
    "opportunity_clarity_comments": "Comentários - Clareza sobre Possibilidades de Carreira",
    "permanence_expectation": "Expectativa de Permanência",
    "permanence_expectation_comments": "Comentários - Expectativa de Permanência",
    "enps": "eNPS",
    "enps_comments": "[Aberta] eNPS",
}

SCORE_FIELDS = (
    "interest_in_position",
    "contribution",
    "learning_and_development",
    "feedback",
    "manager_interaction",
    "opportunity_clarity",
    "permanence_expectation",
    "enps",
)


class EmployeeFeedback:
    def __init__(self, feedback: dict):
        data = {field: feedback.get(column) for field, column in COLUMN_MAP.items()}
        for field, value in data.items():
            if isinstance(value, str):
                data[field] = value.strip() or None
        for field in SCORE_FIELDS:
            value = data[field]
            if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value):
                data[field] = int(value)
        value = data["response_date"]
        if isinstance(value, str):
            try:
                data["response_date"] = datetime.strptime(value, "%d/%m/%Y").date().isoformat()
            except ValueError:
                pass  # The payload model also accepts ISO dates and rejects invalid values.
        self.payload = FeedbackCreate.model_validate(data)

    def to_dict(self):
        return self.payload.model_dump(mode="json")
