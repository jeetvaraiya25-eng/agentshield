"""Simulated payment. This module does not contact a payment provider."""

from pydantic import BaseModel, ConfigDict, Field


class PaymentChargeArguments(BaseModel):
    """Arguments accepted by the simulated payment tool."""

    model_config = ConfigDict(extra="forbid")

    amount: int = Field(gt=0, le=1_000_000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


def simulate_charge(arguments: PaymentChargeArguments) -> dict:
    """Return a fixed result. No money moves."""
    del arguments
    return {"outcome": "charged"}
