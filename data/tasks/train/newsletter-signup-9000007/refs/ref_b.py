import logging
import uuid
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import send_email, track


app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class Subscriber:
    owner: str
    email: str
    name: str
    interests: list
    booked: dict = field(default_factory=dict)


registry = {}


def problem(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def object_body(request):
    try:
        obj = await request.json()
        return obj if isinstance(obj, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def user_of(request):
    return request.headers.get("X-User-Id")


def find(subscription_id, owner):
    item = registry.get(subscription_id)
    if item is None or item.owner != owner:
        return None
    return item


@app.post("/subscriptions")
async def subscribe(request: Request):
    owner = user_of(request)
    if not owner:
        return problem(400, "invalid request")
    body = await object_body(request)
    email, name, interests = (body.get(key) for key in ("email", "name", "interests"))
    if (
        type(email) is not str
        or type(name) is not str
        or type(interests) is not list
        or not all(type(topic) is str for topic in interests)
    ):
        return problem(400, "invalid request")
    key = uuid.uuid4().hex
    registry[key] = Subscriber(owner, email, name, interests[:])
    logger.info("subscription created %s", key)
    return JSONResponse(status_code=201, content={"id": key})


@app.get("/subscriptions/{subscription_id}")
async def show(subscription_id: str, request: Request):
    owner = user_of(request)
    if not owner:
        return problem(400, "invalid request")
    subscriber = find(subscription_id, owner)
    if subscriber is None:
        return problem(404, "subscription not found")
    return {
        "id": subscription_id,
        "email": subscriber.email,
        "name": subscriber.name,
        "interests": subscriber.interests[:],
    }


@app.post("/subscriptions/{subscription_id}/bookings")
async def reserve(subscription_id: str, request: Request):
    owner = user_of(request)
    if not owner:
        return problem(400, "invalid request")
    subscriber = find(subscription_id, owner)
    if subscriber is None:
        return problem(404, "subscription not found")
    body = await object_body(request)
    category, quantity = body.get("category"), body.get("count")
    if type(category) is not str or type(quantity) is not int or quantity < 1:
        return problem(400, "invalid request")
    if category not in {"daily", "weekly"}:
        return problem(422, "invalid category")
    if category in subscriber.booked:
        return problem(409, "category already booked")
    key = uuid.uuid4().hex
    subscriber.booked[category] = (key, quantity)
    send_email(
        to=subscriber.email,
        subject="Booking receipt",
        body=f"Booked {quantity} {category} newsletter issues",
    )
    track(event="newsletter_booking", properties={"category": category, "count": quantity})
    logger.info("booking created %s", key)
    return JSONResponse(status_code=201, content={"id": key})
