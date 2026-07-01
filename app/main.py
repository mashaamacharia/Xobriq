import hashlib
import json
from sqlalchemy import select
from uuid import UUID

from fastapi import FastAPI, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db, engine, Base
from app.models import Payout, PayoutEvent
from app.schemas import DisburseRequest, DisburseResponse
from app.mpesa_mock import send_to_mpesa, MpesaTimeoutError, MpesaProviderError
from app.redis_client import redis_client
from app.config import settings

app = FastAPI(
    title="Xobriq Idempotent Payouts",
    description="B2B bulk disbursement API with safe idempotent payment handling",
    version="0.2.0",
)


@app.on_event("startup")
async def on_startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/disburse", response_model=DisburseResponse, status_code=201)
async def disburse(
    req: DisburseRequest,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    simulate_failure: float = 0.0,
    simulate_timeout: float = 0.0,
    simulate_latency: float = 0.5,
):
    # --- step 1: compute request fingerprint ---
    request_hash = hashlib.sha256(
        json.dumps({
            "recipient_msisdn": req.recipient_msisdn,
            "amount": str(req.amount),
            "currency": req.currency,
        }, sort_keys=True).encode()
    ).hexdigest()

    redis_key = f"idem:{idempotency_key}"

    # --- step 2: atomic SETNX in Redis ---
    acquired = await redis_client.set(
        redis_key,
        json.dumps({"status": "processing", "hash": request_hash}),
        nx=True,
        ex=settings.idempotency_key_ttl_seconds,
    )

    # --- step 3: key already exists, handle the duplicate ---
    if not acquired:
        existing = await redis_client.get(redis_key)
        existing_data = json.loads(existing)

        # fingerprint mismatch — same key, different payload, client error
        if existing_data["hash"] != request_hash:
            raise HTTPException(
                status_code=422,
                detail="Idempotency-Key reused with a different request payload."
            )

        # still processing — first request is in-flight
        if existing_data["status"] == "processing":
            raise HTTPException(
                status_code=409,
                detail="A request with this Idempotency-Key is already being processed."
            )

        # already completed — return the cached response
        if existing_data["status"] in ("succeeded", "failed"):
            return DisburseResponse(**existing_data["response"])

    # --- step 4: new request — write to Postgres and call provider ---
    payout = Payout(
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        status="pending",
        amount=req.amount,
        recipient_msisdn=req.recipient_msisdn,
        currency=req.currency,
    )
    db.add(payout)
    await db.flush()

    db.add(PayoutEvent(
        payout_id=payout.id,
        event_type="request_received",
        payload=req.model_dump(),
    ))
    payout.status = "processing"
    await db.commit()

    # --- step 5: call mock M-Pesa ---
    try:
        provider_ref = await send_to_mpesa(
            req.recipient_msisdn,
            req.amount,
            simulate_latency_seconds=simulate_latency,
            failure_rate=simulate_failure,
            timeout_rate=simulate_timeout,
        )
        payout.status = "succeeded"
        payout.provider_ref = provider_ref
        db.add(PayoutEvent(
            payout_id=payout.id,
            event_type="provider_succeeded",
            payload={"provider_ref": provider_ref},
        ))

    except MpesaTimeoutError as e:
        payout.status = "failed"
        db.add(PayoutEvent(
            payout_id=payout.id,
            event_type="provider_timed_out",
            payload={"error": str(e)},
        ))

    except MpesaProviderError as e:
        payout.status = "failed"
        db.add(PayoutEvent(
            payout_id=payout.id,
            event_type="provider_failed",
            payload={"error": str(e)},
        ))

    await db.commit()
    await db.refresh(payout)

    # --- step 6: update Redis with final status and cached response ---
    response_data = {
        "id": str(payout.id),
        "status": payout.status,
        "provider_ref": payout.provider_ref,
        "idempotency_key": idempotency_key,
    }
    await redis_client.set(
        redis_key,
        json.dumps({"status": payout.status, "hash": request_hash, "response": response_data}),
        ex=settings.idempotency_key_ttl_seconds,
    )

    return DisburseResponse(**response_data)

@app.get("/payouts/{payout_id}")
async def get_payout(payout_id: UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Payout).where(Payout.id == payout_id)
    )
    payout = result.scalar_one_or_none()

    if not payout:
        raise HTTPException(status_code=404, detail="Payout not found")

    return DisburseResponse.model_validate(payout)


@app.get("/payouts/{payout_id}/events")
async def get_payout_events(payout_id: UUID, db: AsyncSession = Depends(get_db)):
    # confirm payout exists first
    payout_result = await db.execute(
        select(Payout).where(Payout.id == payout_id)
    )
    payout = payout_result.scalar_one_or_none()

    if not payout:
        raise HTTPException(status_code=404, detail="Payout not found")

    # fetch all events in chronological order
    events_result = await db.execute(
        select(PayoutEvent)
        .where(PayoutEvent.payout_id == payout_id)
        .order_by(PayoutEvent.created_at.asc())
    )
    events = events_result.scalars().all()

    return {
        "payout_id": str(payout_id),
        "status": payout.status,
        "total_events": len(events),
        "events": [
            {
                "event_type": e.event_type,
                "payload": e.payload,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ],
    }