import os
from dotenv import load_dotenv

load_dotenv()

class Config():
    def __init__(self):
        self.pin_api_host = os.getenv('PIN_API_HOST')
        self.processor_user_agent = os.getenv('PROCESSOR_USER_AGENT')
        self.s3_source = os.getenv('S3_SOURCE')