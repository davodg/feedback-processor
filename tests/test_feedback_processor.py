import os
import tempfile
import unittest
import pathlib
import sys
from unittest import mock

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
FP_DIR = ROOT_DIR
UNDERSCORE_PKG_DIR = ROOT_DIR.parent / 'feedback_processor'
for p in [str(FP_DIR), str(UNDERSCORE_PKG_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from models.employee_feedback import EmployeeFeedback
from processor import Processor
import main as fp_main
from services.pin_api import PinApi


class TestEmployeeFeedbackProcessor(unittest.TestCase):

    def test_employee_feedback_to_dict(self):
        raw = {
            'id': 123,
            'nome': 'Alice',
            'email': 'alice@example.com',
            'celular': '555-1234',
            'email_corporativo': 'alice@corp.com',
            'area': 'Engineering',
            'localidade': 'Sao Paulo',
            'tempo_de_empresa': '2 years',
            'genero': 'F',
            'geracao': 'Millennial',
            'n0_empresa': 'Acme Corp',
            'n1_diretoria': 'R&D',
            'n2_gerencia': 'Software',
            'n3_coordenacao': 'Backend',
            'n4_area': 'API',
            'Data da Resposta': '2023-10-29',
            'Interesse no Cargo': 5,
            'Comentários - Interesse no Cargo': 'Interested',
            'Contribuição': 4,
            'Comentários - Contribuição': 'Good',
            'Aprendizado e Desenvolvimento': 3,
            'Comentários - Aprendizado e Desenvolvimento': 'Average',
            'Feedback': 2,
            'Comentários - Feedback': 'Needs improvement',
            'Interação com Gestor': 4,
            'Comentários - Interação com Gestor': 'Positive',
            'Clareza sobre Possibilidades de Carreira': 3,
            'Comentários - Clareza sobre Possibilidades de Carreira': 'Not clear',
            'Expectativa de Permanência': 2,
            'Comentários - Expectativa de Permanência': 'Low',
            'eNPS': 10,
            '[Aberta] eNPS': 'Great place to work'
        }
        feedback = EmployeeFeedback(raw)
        result = feedback.to_dict()
        self.assertEqual(result['id'], 123)
        self.assertEqual(result['name'], 'Alice')
        self.assertEqual(result['email'], 'alice@example.com')
        self.assertEqual(result['phone_number'], '555-1234')
        self.assertEqual(result['corporate_email'], 'alice@corp.com')
        self.assertEqual(result['l0_company'], 'Acme Corp')
        self.assertEqual(result['l4_area'], 'API')
        self.assertEqual(result['interest_in_position_comments'], 'Interested')
        self.assertEqual(result['enps_comments'], 'Great place to work')

    def test_processor_process_csv(self):
        with tempfile.NamedTemporaryFile('w+', delete=False, suffix='.csv') as tmp:
            tmp.write('nome;email;celular;area;Data da Resposta;eNPS\n')
            tmp.write('Bob;bob@example.com;555-9876;Sales;29/10/2025;8\n')
            tmp.flush()
            file_path = tmp.name
        try:
            processor = Processor()
            feedbacks = processor.process_csv(file_path)
            self.assertEqual(len(feedbacks), 1)
            fb = feedbacks[0]
            self.assertEqual(fb['name'], 'Bob')
            self.assertEqual(fb['email'], 'bob@example.com')
            self.assertEqual(fb['phone_number'], '555-9876')
            self.assertEqual(fb['department'], 'Sales')
            self.assertEqual(fb['response_date'], '29/10/2025')
            self.assertEqual(fb['enps'], 8)
        finally:
            os.remove(file_path)

    def test_save_to_db_calls_pin_api(self):
        calls = []

        class DummyApi:
            def post(self, path, payload, headers={}):
                calls.append((path, payload))

        with mock.patch.object(fp_main, 'PinApi', return_value=DummyApi()):
            feedback_data = [
                {'id': 1, 'name': 'John'},
                {'id': 2, 'name': 'Jane'},
            ]
            fp_main._save_to_db(feedback_data)
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], '/feedback')
            self.assertEqual(calls[0][1]['id'], 1)
            self.assertEqual(calls[1][1]['id'], 2)

    def test_save_to_db_continues_on_exception(self):
        calls = []

        class FailingApi:
            def __init__(self):
                self.counter = 0

            def post(self, path, payload, headers={}):
                self.counter += 1
                if self.counter == 1:
                    raise Exception('boom')
                calls.append((path, payload))

        with mock.patch.object(fp_main, 'PinApi', return_value=FailingApi()):
            feedback_data = [
                {'id': 1, 'name': 'John'},
                {'id': 2, 'name': 'Jane'},
            ]
            fp_main._save_to_db(feedback_data)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1]['id'], 2)


class TestPinApi(unittest.TestCase):
    def _make_response(self, status_code, text="OK"):
        class DummyResp:
            def __init__(self, code, text):
                self.status_code = code
                self.text = text

            def raise_for_status(self):
                if 400 <= self.status_code < 600:
                    # Simulate the requests library's HTTPError
                    raise Exception(text)

        return DummyResp(status_code, text)

    def test_post_retries_until_success(self):
        responses = [
            self._make_response(500),
            self._make_response(503),
            self._make_response(200),
        ]

        def fake_post(url, json=None, headers=None):
            return responses.pop(0)

        with mock.patch('services.pin_api.requests.post', side_effect=fake_post):
            api = PinApi()
            api.config.pin_api_host = 'http://localhost'
            api.config.processor_user_agent = 'unittest'
            response = api.post('/test', {'foo': 'bar'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(responses), 0)

    def test_post_raises_on_client_error(self):
        def fake_post(url, json=None, headers=None):
            return self._make_response(400)

        with mock.patch('services.pin_api.requests.post', side_effect=fake_post):
            api = PinApi()
            api.config.pin_api_host = 'http://localhost'
            api.config.processor_user_agent = 'unittest'
            with self.assertRaises(Exception):
                api.post('/test', {'foo': 'bar'})