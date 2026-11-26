from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: str
    password: str = Field(min_length=12, max_length=128, repr=False)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, value: str) -> str:
        import re
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9_]{3,32}", value):
            raise ValueError("Username must contain 3–32 ASCII letters, digits or underscores")
        return value


class Registration(Credentials):
    research_consent: bool = False


class Consent(Input):
    research_consent: bool


ConsentPurpose = Literal["research", "product_personalization"]
ConsentStatus = Literal["granted", "withdrawn"]


class ConsentActionInput(Input):
    request_id: UUID
    policy_version: str = Field(min_length=1, max_length=64)

    @field_validator("request_id")
    @classmethod
    def reject_nil_request_id(cls, value: UUID) -> UUID:
        if value.int == 0:
            raise ValueError("request_id must not be the nil UUID")
        return value

    @field_validator("policy_version", mode="before")
    @classmethod
    def normalize_policy_version(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class ConsentGrantInput(ConsentActionInput):
    pass


class ConsentWithdrawalInput(ConsentActionInput):
    pass


class ConsentResponse(Input):
    purpose: ConsentPurpose
    status: ConsentStatus
    policy_version: str = Field(min_length=1, max_length=64)
    effective_at: datetime

    @field_validator("policy_version")
    @classmethod
    def reject_blank_policy_version(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("policy_version must not be empty")
        return value


class DeleteAccount(Input):
    password: str = Field(min_length=12, max_length=128, repr=False)


class NewGame(Input):
    request_id: UUID
    difficulty: int | None = Field(default=None, ge=1, le=5, strict=True)


class GuessInput(NewGame):
    word: str

    @field_validator("word")
    @classmethod
    def normalize_word(cls, value: str) -> str:
        import re
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z]{5}", value):
            raise ValueError("Guess must be five ASCII letters")
        return value


class HintInput(Input):
    request_id: UUID
    position: int = Field(ge=0, le=4)
