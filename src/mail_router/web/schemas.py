from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from mail_router.domain.routing import check_address


class RouteRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"email": "jan.nowak@example.com", "message": "Nie działa mi komputer"}]
        },
    )
    email: EmailStr
    message: str = Field(min_length=1, max_length=4000)

    @field_validator("email", mode="before")
    @classmethod
    def validate_address(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Invalid address")
        return check_address(value)

    @field_validator("message")
    @classmethod
    def validate_body(cls, value: str) -> str:
        if not value.strip() or "\0" in value:
            raise ValueError("Provide non-blank text without NUL characters")
        return value


class Receipt(BaseModel):
    id: UUID
    status_url: str


class Error(BaseModel):
    detail: str
