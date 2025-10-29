from config import Config
import requests


class PinApi(object):
    def __init__(self):
        self.config = Config()
        self.base_url = self.config.pin_api_host

    def get(self, path, headers={}, params={}):
        endpoint = f"{self.base_url}{path}"
        headers = self._prepare_headers(headers)

        try:
            status_code = None
            while not status_code or status_code >= 500:
                response = requests.get(
                    endpoint, headers=headers, params=params)
                status_code = response.status_code

            response.raise_for_status()
            return response
        except requests.exceptions.HTTPError as e:
            error = dict({"error": e, "message": e.response.text})
            raise Exception(error)

    def post(self, path, payload, headers={}):
        endpoint = f"{self.base_url}{path}"
        headers = self._prepare_headers(headers)

        try:
            status_code = None
            while not status_code or status_code >= 500:
                response = requests.post(
                    endpoint, json=payload, headers=headers)
                status_code = response.status_code

            response.raise_for_status()
            return response
        except requests.exceptions.HTTPError as e:
            error = dict({"error": e, "message": e.response.text})
            raise Exception(error)

    def put(self, path, payload, headers={}):
        endpoint = f"{self.base_url}{path}"
        headers = self._prepare_headers(headers)

        try:
            status_code = None
            while not status_code or status_code >= 500:
                response = requests.put(
                    endpoint, json=payload, headers=headers)
                status_code = response.status_code

            response.raise_for_status()
            return response
        except requests.exceptions.HTTPError as e:
            error = dict({"error": e, "message": e.response.text})
            raise Exception(error)

    def delete(self, path, headers={}):
        endpoint = f"{self.base_url}{path}"
        headers = self._prepare_headers(headers)

        try:
            status_code = None
            while not status_code or status_code >= 500:
                response = requests.delete(endpoint, headers=headers)
                status_code = response.status_code

            response.raise_for_status()
            return response
        except requests.exceptions.HTTPError as e:
            error = dict({"error": e, "message": e.response.text})
            raise Exception(error)

    def _prepare_headers(self, headers):
        headers.update(
            {
                "User-Agent": self.config.processor_user_agent,
                "Content-Type": "application/json",
            }
        )
        return headers
