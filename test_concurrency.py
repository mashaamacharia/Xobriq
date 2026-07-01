import asyncio
import httpx
import uuid


API_URL = "http://localhost:8000/disburse"
CONCURRENT_REQUESTS = 20
IDEMPOTENCY_KEY = f"concurrency-test-{uuid.uuid4()}"  # fresh key every run

PAYLOAD = {
    "recipient_msisdn": "254712345678",
    "amount": 1000,
    "currency": "KES",
}


async def send_request(client: httpx.AsyncClient, request_num: int) -> dict:
    try:
        response = await client.post(
            API_URL,
            json=PAYLOAD,
            headers={
                "Idempotency-Key": IDEMPOTENCY_KEY,
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )
        return {
            "request": request_num,
            "status_code": response.status_code,
            "body": response.json(),
        }
    except Exception as e:
        return {
            "request": request_num,
            "status_code": 0,
            "body": {"error": str(e)},
        }


async def main():
    print(f"\n{'='*60}")
    print(f"  Xobriq Idempotency Concurrency Test")
    print(f"{'='*60}")
    print(f"  Firing {CONCURRENT_REQUESTS} simultaneous requests")
    print(f"  Idempotency-Key: {IDEMPOTENCY_KEY}")
    print(f"  Payload: {PAYLOAD}")
    print(f"{'='*60}\n")

    async with httpx.AsyncClient() as client:
        tasks = [
            send_request(client, i + 1)
            for i in range(CONCURRENT_REQUESTS)
        ]
        results = await asyncio.gather(*tasks)

    # --- analyse results ---
    succeeded = [r for r in results if r["status_code"] == 201]
    cached    = [r for r in results if r["status_code"] == 200]
    conflict  = [r for r in results if r["status_code"] == 409]
    errors    = [r for r in results if r["status_code"] not in (200, 201, 409)]

    print(f"  RESULTS SUMMARY")
    print(f"  {'─'*40}")
    print(f"  201 Created  (real payout)   : {len(succeeded)}")
    print(f"  200 OK       (cached replay) : {len(cached)}")
    print(f"  409 Conflict (in-flight)     : {len(conflict)}")
    print(f"  Errors                       : {len(errors)}")
    print(f"  {'─'*40}")
    print(f"  Total requests               : {len(results)}")

    # --- the critical assertion ---
    unique_payout_ids = set()
    unique_provider_refs = set()

    for r in results:
        body = r["body"]
        if "id" in body:
            unique_payout_ids.add(body["id"])
        if "provider_ref" in body and body["provider_ref"]:
            unique_provider_refs.add(body["provider_ref"])

    print(f"\n  IDEMPOTENCY PROOF")
    print(f"  {'─'*40}")
    print(f"  Unique payout IDs      : {len(unique_payout_ids)}")
    print(f"  Unique provider refs   : {len(unique_provider_refs)}")

    if unique_payout_ids:
        print(f"  Payout ID              : {next(iter(unique_payout_ids))}")
    if unique_provider_refs:
        print(f"  Provider ref           : {next(iter(unique_provider_refs))}")

    print(f"\n  {'─'*40}")

    if len(unique_payout_ids) == 1 and len(unique_provider_refs) == 1:
        print(f"  ✅ PASSED — 20 concurrent requests produced exactly 1 payout")
    else:
        print(f"  ❌ FAILED — multiple payouts detected, idempotency guard broken")

    print(f"  {'─'*40}\n")

    if errors:
        print(f"\n  ERRORS")
        for r in errors:
            print(f"  Request {r['request']}: {r['status_code']} — {r['body']}")


if __name__ == "__main__":
    asyncio.run(main())