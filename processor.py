import csv

from pydantic import ValidationError

from models.employee_feedback import COLUMN_MAP, EmployeeFeedback
from models.payload import FeedbackCreate


class CsvValidationError(ValueError):
    pass


class Processor:
    def iter_feedback(self, file_path):
        with open(file_path, encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source, delimiter=";", strict=True)
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                raise CsvValidationError("CSV contains duplicate column names")
            required = {
                COLUMN_MAP[name]
                for name, field in FeedbackCreate.model_fields.items()
                if field.is_required()
            }
            missing = sorted(required - set(headers))
            if missing:
                raise CsvValidationError("Missing required CSV columns: " + ", ".join(missing))
            try:
                for row in reader:
                    line = reader.line_num
                    if None in row or any(value is None for value in row.values()):
                        raise CsvValidationError(
                            f"CSV line {line}: column count does not match header"
                        )
                    try:
                        yield line, EmployeeFeedback(row).to_dict()
                    except ValidationError as exc:
                        details = ", ".join(
                            f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in exc.errors()
                        )
                        raise CsvValidationError(f"CSV line {line}: {details}") from None
            except csv.Error:
                raise CsvValidationError(
                    f"Invalid CSV syntax near line {reader.line_num}"
                ) from None

    def process_csv(self, file_path):
        return [item for _, item in self.iter_feedback(file_path)]
