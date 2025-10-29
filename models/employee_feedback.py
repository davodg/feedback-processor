from datetime import datetime


class EmployeeFeedback(object):
    def __init__(self, feedback: dict):
        self.id = feedback.get('id')
        self.name = feedback.get('nome')
        self.email = feedback.get('email')
        self.phone_number = feedback.get('celular')
        self.corporate_email = feedback.get('email_corporativo')
        self.department = feedback.get('area')
        self.location = feedback.get('localidade')
        self.company_tenure = feedback.get('tempo_de_empresa')
        self.gender = feedback.get('genero')
        self.generation = feedback.get('geracao')
        self.company_level_0 = feedback.get('n0_empresa')
        self.directorate_level_1 = feedback.get('n1_diretoria')
        self.management_level_2 = feedback.get('n2_gerencia')
        self.coordination_level_3 = feedback.get('n3_coordenacao')
        self.area_level_4 = feedback.get('n4_area')
        self.response_date = feedback.get('Data da Resposta')
        self.interest_in_position = feedback.get('Interesse no Cargo')
        self.interest_in_position_comments = feedback.get('Comentários - Interesse no Cargo')
        self.contribution = feedback.get('Contribuição')
        self.contribution_comments = feedback.get('Comentários - Contribuição')
        self.learning_and_development = feedback.get('Aprendizado e Desenvolvimento')
        self.learning_and_development_comments = feedback.get('Comentários - Aprendizado e Desenvolvimento')
        self.feedback = feedback.get('Feedback')
        self.feedback_comments = feedback.get('Comentários - Feedback')
        self.manager_interaction = feedback.get('Interação com Gestor')
        self.manager_interaction_comments = feedback.get('Comentários - Interação com Gestor')
        self.opportunity_clarity = feedback.get('Clareza sobre Possibilidades de Carreira')
        self.opportunity_clarity_comments = feedback.get('Comentários - Clareza sobre Possibilidades de Carreira')
        self.permanence_expectation = feedback.get('Expectativa de Permanência')
        self.permanence_expectation_comments = feedback.get('Comentários - Expectativa de Permanência')
        self.enps = feedback.get('eNPS')
        self.enps_comments = feedback.get('[Aberta] eNPS')

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "phone_number": self.phone_number,
            "corporate_email": self.corporate_email,
            "department": self.department,
            "location": self.location,
            "company_tenure": self.company_tenure,
            "gender": self.gender,
            "generation": self.generation,
            "l0_company": self.company_level_0,
            "l1_directorate": self.directorate_level_1,
            "l2_management": self.management_level_2,
            "l3_coordination": self.coordination_level_3,
            "l4_area": self.area_level_4,
            "response_date": self.response_date,
            "interest_in_position": self.interest_in_position,
            "interest_in_position_comments": self.interest_in_position_comments,
            "contribution": self.contribution,
            "contribution_comments": self.contribution_comments,
            "learning_and_development": self.learning_and_development,
            "learning_and_development_comments": self.learning_and_development_comments,
            "feedback": self.feedback,
            "feedback_comments": self.feedback_comments,
            "manager_interaction": self.manager_interaction,
            "manager_interaction_comments": self.manager_interaction_comments,
            "opportunity_clarity": self.opportunity_clarity,
            "opportunity_clarity_comments": self.opportunity_clarity_comments,
            "permanence_expectation": self.permanence_expectation,
            "permanence_expectation_comments": self.permanence_expectation_comments,
            "enps": self.enps,
            "enps_comments": self.enps_comments,
        }