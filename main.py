from processor import Processor
from helpers.file_finder import FileFinder
from services.pin_api import PinApi


def main():
    finder = FileFinder()
    file_path = finder.search_file_locally()
    if not file_path:
        file_path = finder.download_file_from_source()

    processor = Processor()
    feedback_data = processor.process_csv(file_path)
    _save_to_db(feedback_data)


def _save_to_db(feedback_data):
    pin_api = PinApi()
    for feedback in feedback_data:
        try:
            pin_api.post('/feedback', feedback)
            print(f"Feedback processed!")
        except Exception as e:
            print(f"Failed to save feedback: {e}")


if __name__ == "__main__":
    main()