import uuid
from pydantic import BaseModel, Field, field_validator


class DisburseRequest(BaseModel):
    recipient_msisdn: str = Field(..., examples=["254712345678"])
    amount: float = Field(..., gt=0)
    currency: str = Field(default="KES")

    @field_validator("recipient_msisdn")
    @classmethod
    def validate_msisdn(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith("254") or not v[3:].isdigit() or len(v) != 12:
            raise ValueError("recipient_msisdn must be a 12-digit Safaricom number starting with 254")
        return v

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        allowed = {"KES", "USD", "UGX"}
        v = v.upper().strip()
        if v not in allowed:
            raise ValueError(f"currency must be one of {allowed}")
        return v


class DisburseResponse(BaseModel):
    payout_id: uuid.UUID
    status: str
    provider_ref: str | None = None
    idempotency_key: str

    model_config = {"from_attributes": True}