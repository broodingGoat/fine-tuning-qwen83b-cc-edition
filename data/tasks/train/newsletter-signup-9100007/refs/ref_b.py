import logging
from dataclasses import dataclass
from datetime import date

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
entries = []
allowed = ("tech", "arts")


@dataclass
class Entry:
    number: int
    owner: str
    email: str
    name: str
    birthday: str
    interests: list
    category: str


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def problem_response(request, exc):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


@app.exception_handler(Exception)
async def unexpected(request, exc):
    logger.error("request failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Problem(422, "Invalid input")
    if not isinstance(value, dict):
        raise Problem(422, "Invalid input")
    return value


def required_string(value, key):
    if key not in value or not isinstance(value[key], str):
        raise Problem(422, "Invalid input")
    return value[key]


def category_from(value):
    category = required_string(value, "category")
    if category not in allowed:
        raise Problem(422, "Invalid category")
    return category


def identity(header):
    if not header:
        raise Problem(422, "Missing caller")
    return header


@app.post("/subscriptions")
async def add(request: Request, x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    data = await object_body(request)
    email = required_string(data, "email")
    name = required_string(data, "name")
    birthday = required_string(data, "date_of_birth")
    category = category_from(data)
    interests = data.get("interests")
    if not isinstance(interests, list) or any(not isinstance(x, str) for x in interests):
        raise Problem(422, "Invalid input")
    try:
        born = date.fromisoformat(birthday)
    except ValueError:
        raise Problem(422, "Invalid date")
    today = date.today()
    if (today.year, today.month, today.day) < (born.year + 18, born.month, born.day):
        raise Problem(409, "Signup unavailable")
    if any(entry.owner == owner and entry.email == email for entry in entries):
        raise Problem(409, "Subscription already exists")
    number = len(entries) + 1
    entries.append(Entry(number, owner, email, name, birthday, interests[:], category))
    integrations.send_email(email, "Subscription confirmed", "Welcome to the newsletter")
    logger.info("created subscription %d", number)
    return {"id": number}


@app.get("/subscriptions/{id}")
def get(id: int, x_user_id: str | None = Header(default=None)):
    owner = identity(x_user_id)
    match = next((entry for entry in entries if entry.number == id and entry.owner == owner), None)
    if match is None:
        raise Problem(404, "Subscription not found")
    logger.info("read subscription %d", id)
    return {
        "id": match.number, "email": match.email, "name": match.name,
        "date_of_birth": match.birthday, "interests": match.interests[:],
        "category": match.category,
    }


@app.post("/admin/reports/weekly")
async def report(request: Request):
    category = category_from(await object_body(request))
    total = sum(entry.category == category for entry in entries)
    integrations.track("weekly_subscriptions", {"category": category, "count": total})
    logger.info("generated weekly report")
    return {"category": category, "count": total}
