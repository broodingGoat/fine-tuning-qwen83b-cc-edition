import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
subscriptions = {}
serial = count(1)


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    return request.headers.get("X-User-Id") or None


def owned(sid, user):
    record = subscriptions.get(sid)
    return record if record is not None and record["owner"] == user else None


@app.post("/subscriptions")
async def create(request: Request):
    user = caller(request)
    if not user:
        return failure(400, "invalid request")
    data = await payload(request)
    if (
        data is None
        or not isinstance(data.get("email"), str)
        or not isinstance(data.get("name"), str)
        or not isinstance(data.get("interests"), list)
        or any(not isinstance(item, str) for item in data["interests"])
    ):
        return failure(400, "invalid request")
    sid = f"s{next(serial)}"
    subscriptions[sid] = {
        "owner": user,
        "email": data["email"],
        "name": data["name"],
        "interests": list(data["interests"]),
        "bookings": {},
    }
    log.info("subscription created id=%s", sid)
    return JSONResponse({"id": sid}, status_code=201)


@app.get("/subscriptions/{subscription_id}")
async def read(subscription_id: str, request: Request):
    user = caller(request)
    if not user:
        return failure(400, "invalid request")
    record = owned(subscription_id, user)
    if record is None:
        return failure(404, "subscription not found")
    return {
        "id": subscription_id,
        "email": record["email"],
        "name": record["name"],
        "interests": record["interests"],
    }


@app.post("/subscriptions/{subscription_id}/bookings")
async def book(subscription_id: str, request: Request):
    user = caller(request)
    if not user:
        return failure(400, "invalid request")
    record = owned(subscription_id, user)
    if record is None:
        return failure(404, "subscription not found")
    data = await payload(request)
    if (
        data is None
        or not isinstance(data.get("category"), str)
        or type(data.get("count")) is not int
        or data["count"] <= 0
    ):
        return failure(400, "invalid request")
    category, amount = data["category"], data["count"]
    if category not in ("daily", "weekly"):
        return failure(422, "invalid category")
    if category in record["bookings"]:
        return failure(409, "category already booked")
    bid = f"b{next(serial)}"
    record["bookings"][category] = bid
    integrations.send_email(
        record["email"], "Booking receipt", f"Booked {amount} {category} newsletter issues"
    )
    integrations.track(
        "newsletter_booking",
        {
            "category": category,
            "count": amount,
            "email": record["email"],
            "name": record["name"],
            "interests": record["interests"],
        },
    )
    log.info("booking created id=%s", bid)
    return JSONResponse({"id": bid}, status_code=201)
