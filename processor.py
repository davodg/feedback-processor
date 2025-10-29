from models.employee_feedback import EmployeeFeedback
import pandas as pd


class Processor(object):
    def process_csv(self, file_path):
        df = pd.read_csv(file_path, sep=';')
        feedback_list = []
        for _, row in df.iterrows():
            feedback_dict = row.to_dict()
            feedback = EmployeeFeedback(feedback_dict)
            feedback_list.append(feedback.to_dict())
        return feedback_list