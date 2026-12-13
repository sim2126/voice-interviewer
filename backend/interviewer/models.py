from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=90)]
QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=360)
]
CriteriaText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=450)
]


class CompetencyDraft(BaseModel):
    name: ShortText
    criteria: CriteriaText


class InterviewDraft(BaseModel):
    title: ShortText
    duration_minutes: int = Field(ge=2, le=30)
    questions: list[QuestionText] = Field(min_length=1, max_length=8)
    competencies: list[CompetencyDraft] = Field(min_length=1, max_length=8)


class Consent(BaseModel):
    accepted: Annotated[bool, Field(strict=True)]


class RecruiterLogin(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
