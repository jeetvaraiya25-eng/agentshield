"""Request and response shapes for human registration and login."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserRegister(BaseModel):
    """Opens a human account. The password is hashed before it is stored."""

    email: str = Field(min_length=3, max_length=254)
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("email")
    @classmethod
    def email_must_have_a_domain(cls, value: str) -> str:
        if "@" not in value or value.startswith("@") or value.endswith("@") or " " in value:
            raise ValueError("Enter a valid email address.")
        return value

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class UserLogin(BaseModel):
    """Signs a human in. The response never includes the password."""

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class UserRead(BaseModel):
    """A human account without the password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    name: str
    status: str


class AuthSessionRead(BaseModel):
    """The logged-in user and the CSRF token that must be sent on later changes."""

    user: UserRead
    csrf_token: str
