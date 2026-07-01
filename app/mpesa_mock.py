import asyncio
import random
import uuid


class MpesaTimeoutError(Exception):
    pass


class MpesaProviderError(Exception):
    pass


async def send_to_mpesa(
    recipient_msisdn: str,
    amount: float,
    *,
    simulate_latency_seconds: float = 0.5,
    failure_rate: float = 0.0,
    timeout_rate: float = 0.0,
) -> str:
    """
    Simulates an M-Pesa B2C disbursement call.
    Returns a provider transaction reference on success.

    Parameters
    ----------
    simulate_latency_seconds : float
        How long the "network call" takes. Default 0.5s.
        Crank this up to 3-5s when testing in-flight duplicate handling.

    failure_rate : float  (0.0 - 1.0)
        Probability the provider rejects the disbursement outright.

    timeout_rate : float  (0.0 - 1.0)
        Probability the call times out before a response arrives.
    """
    await asyncio.sleep(simulate_latency_seconds)

    roll = random.random()

    if roll < timeout_rate:
        raise MpesaTimeoutError(
            f"M-Pesa timed out disbursing KES {amount} to {recipient_msisdn}"
        )

    if roll < timeout_rate + failure_rate:
        raise MpesaProviderError(
            f"M-Pesa rejected disbursement to {recipient_msisdn}"
        )

    return f"MPESA-{uuid.uuid4().hex[:12].upper()}"