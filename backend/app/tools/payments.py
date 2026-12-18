"""Simulated payment. This module does not contact a payment provider."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_RECIPIENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class PaymentChargeArguments(BaseModel):
    """Arguments accepted by the simulated payment tool.

    recipient is an optional simulated application label. It is not a bank
    account, and this simulator does not verify a beneficiary.
    """

    model_config = ConfigDict(extra="forbid")

    amount: int = Field(gt=0, le=1_000_000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    recipient: str | None = None

    @field_validator("recipient", mode="before")
    @classmethod
    def recipient_is_a_label(cls, value: object) -> object:
        if value is None:
            return None
        if type(value) is not str or _RECIPIENT.fullmatch(value) is None:
            raise ValueError("invalid recipient")
        return value


def simulate_charge(arguments: PaymentChargeArguments) -> dict:
    """Return a fixed result. No money moves."""
    del arguments
    return {"outcome": "charged"}
