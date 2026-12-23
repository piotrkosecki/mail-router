from typing import Self

from pydantic import AnyHttpUrl, EmailStr, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from mail_router.domain.routing import check_address


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr = SecretStr("postgresql://router:local-router@127.0.0.1/router")
    api_key: SecretStr | None = None
    require_api_key: bool = False
    rate_per_minute: int = Field(default=30, ge=1)
    queue_capacity: int = Field(default=1000, ge=1)
    retention_hours: int = Field(default=24, ge=1)
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_seconds: float = Field(default=5, gt=0, le=300)
    poll_seconds: float = Field(default=0.5, gt=0, le=30)
    ollama_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    ollama_model: str = Field(default="qwen2.5:3b", min_length=1)
    model_timeout: float = Field(default=300, gt=0)
    smtp_host: str = Field(default="127.0.0.1", min_length=1)
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_timeout: float = Field(default=10, gt=0)
    smtp_starttls: bool = False
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    mail_from: EmailStr = "router@example.com"

    @field_validator("mail_from", mode="before")
    @classmethod
    def validate_from(cls, value: str) -> str:
        return check_address(value)

    @model_validator(mode="after")
    def check_credentials(self) -> Self:
        if bool(self.smtp_username) != bool(self.smtp_password):
            raise ValueError("Provide both SMTP credentials")
        if self.smtp_username and not self.smtp_starttls:
            raise ValueError("SMTP authentication requires STARTTLS")
        if self.require_api_key and not self.api_key:
            raise ValueError("This deployment requires API_KEY")
        if self.api_key is not None:
            key = self.api_key.get_secret_value()
            if not key or not key.isascii() or not key.isprintable() or " " in key:
                raise ValueError("Invalid API key")
        return self

    @property
    def lease_seconds(self) -> int:
        return int(self.model_timeout + self.smtp_timeout) + 30
