"""Local API transport contract; verified against pin-api by contract tests."""

from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Text255 = Annotated[str, Field(min_length=1, max_length=255)]
Text100 = Annotated[str, Field(min_length=1, max_length=100)]
Text50 = Annotated[str, Field(min_length=1, max_length=50)]
Email = Annotated[EmailStr, Field(max_length=255)]
Score = Annotated[int, Field(strict=True, ge=-2147483648, le=2147483647)]


class FeedbackOptionalFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    phone_number: Annotated[str, Field(max_length=50)] | None = None
    l0_company: Annotated[str, Field(max_length=255)] | None = None
    l1_directorate: Annotated[str, Field(max_length=255)] | None = None
    l2_management: Annotated[str, Field(max_length=255)] | None = None
    l3_coordination: Annotated[str, Field(max_length=255)] | None = None
    l4_area: Annotated[str, Field(max_length=255)] | None = None
    response_date: date | None = None
    interest_in_position_comments: str | None = None
    contribution_comments: str | None = None
    learning_and_development_comments: str | None = None
    feedback_comments: str | None = None
    manager_interaction_comments: str | None = None
    opportunity_clarity_comments: str | None = None
    permanence_expectation_comments: str | None = None
    enps_comments: str | None = None

    @field_validator("response_date", mode="before")
    @classmethod
    def validate_date(cls, value):
        if value is None or type(value) is date:
            return value
        if isinstance(value, str):
            try:
                parsed = date.fromisoformat(value)
                if parsed.isoformat() == value:
                    return parsed
            except ValueError:
                pass
        raise ValueError("Use a date in YYYY-MM-DD format")


class FeedbackCreate(FeedbackOptionalFields):
    name: Text255
    email: Email
    corporate_email: Email
    department: Text255
    location: Text255
    company_tenure: Text100
    gender: Text50
    generation: Text50
    interest_in_position: Score
    contribution: Score
    learning_and_development: Score
    feedback: Score
    manager_interaction: Score
    opportunity_clarity: Score
    permanence_expectation: Score
    enps: Score
