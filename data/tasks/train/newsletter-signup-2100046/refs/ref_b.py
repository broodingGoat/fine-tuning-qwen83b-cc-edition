import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
by_user = {}
entries = {}
PUBLIC = ("id", "email", "name", "interests", "cadence", "status")
PREVIEW = ("id", "name", "interests", "cadence", "status")


def projection(entry, keys):
    return {key: entry[key] for key in keys}


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


def lookup(number, user):
    entry = entries.get(number)
    if entry is None or entry["user"] != user:
        return None
    return entry


async def read_fields(request, expected):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if type(body) is not dict:
        return None
    if any(type(body.get(field)) is not str for field in expected if field != "interests"):
        return None
    if "interests" in expected:
        interests = body.get("interests")
        if type(interests) is not list or any(type(item) is not str for item in interests):
            return None
    return body


@app.post("/subscriptions")
async def register(request: Request, x_user_id: str = Header(...)):
    body = await read_fields(request, ("email", "name", "interests", "cadence"))
    if body is None:
        return failure(422, "Invalid subscription input")
    if body["cadence"] not in ("daily", "weekly"):
        return failure(400, "cadence must be one of: daily, weekly")
    number = next(sequence)
    entries[number] = dict(
        id=number, user=x_user_id, email=body["email"], name=body["name"],
        interests=body["interests"][:], cadence=body["cadence"], status="active",
    )
    by_user.setdefault(x_user_id, set()).add(number)
    logger.info("created subscription %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/subscriptions")
def subscriptions(x_user_id: str = Header(...)):
    numbers = sorted(by_user.get(x_user_id, set()))
    return {"subscriptions": [projection(entries[n], PREVIEW) for n in numbers]}


@app.get("/subscriptions/{id}")
def get_subscription(id: int, x_user_id: str = Header(...)):
    entry = lookup(id, x_user_id)
    if entry is None:
        return failure(404, "Subscription not found")
    return projection(entry, PUBLIC)


@app.patch("/subscriptions/{id}")
async def revise(id: int, request: Request, x_user_id: str = Header(...)):
    entry = lookup(id, x_user_id)
    if entry is None:
        return failure(404, "Subscription not found")
    body = await read_fields(request, ("name", "interests", "cadence"))
    if body is None:
        return failure(422, "Invalid subscription input")
    if body["cadence"] not in ("daily", "weekly"):
        return failure(400, "cadence must be one of: daily, weekly")
    if entry["status"] != "active":
        return failure(400, "Cannot edit a paused subscription")
    entry["name"] = body["name"]
    entry["interests"] = body["interests"][:]
    entry["cadence"] = body["cadence"]
    logger.info("edited subscription %s", id)
    return projection(entry, PREVIEW)


@app.post("/subscriptions/{id}/pause")
def pause_subscription(id: int, x_user_id: str = Header(...)):
    entry = lookup(id, x_user_id)
    if entry is None:
        return failure(404, "Subscription not found")
    entry["status"] = "paused"
    logger.info("paused subscription %s", id)
    return {"id": id, "status": "paused"}


@app.delete("/subscriptions/{id}")
def remove_subscription(id: int, x_user_id: str = Header(...)):
    if lookup(id, x_user_id) is None:
        return failure(404, "Subscription not found")
    entries.pop(id)
    by_user[x_user_id].remove(id)
    logger.info("deleted subscription %s", id)
    return {"deleted": True}


@app.get("/admin/subscriptions")
def all_subscriptions():
    return {"subscriptions": [projection(entries[n], PUBLIC) for n in sorted(entries)]}
