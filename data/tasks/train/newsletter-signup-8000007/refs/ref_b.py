import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.store = {"next_id": 1, "subscribers": {}, "waitlist": {},
                   "monthly_export": {}, "counts": {}}
logger = logging.getLogger("app")


class Invalid(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


@app.exception_handler(Invalid)
async def invalid_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.code)


@app.exception_handler(RequestValidationError)
async def validation_handler(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def actor(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise Invalid(422, "missing user id")
    return user


async def payload(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeError):
        raise Invalid(422, "invalid input")
    if type(obj) is not dict:
        raise Invalid(422, "invalid input")
    return obj


def owned(request, id, collection="subscribers"):
    user = actor(request)
    item = app.state.store[collection].get(id)
    if item is None or item["owner"] != user:
        raise Invalid(404, "not found")
    return item


def public_names(rows):
    return {"subscribers": [{"id": item["id"], "name": item["name"]}
                            for item in rows]}


@app.post("/subscribers", status_code=201)
async def subscribe(request: Request):
    user = actor(request)
    incoming = await payload(request)
    required_strings = ("name", "email", "delivery_state")
    if any(type(incoming.get(key)) is not str for key in required_strings):
        raise Invalid(422, "invalid input")
    interests = incoming.get("interests")
    if type(interests) is not list or any(type(item) is not str for item in interests):
        raise Invalid(422, "invalid input")
    if incoming["delivery_state"] not in ("active", "paused"):
        raise Invalid(400, "delivery_state must be one of: active, paused")
    db = app.state.store
    id = db["next_id"]
    db["next_id"] = id + 1
    original = dict(id=id, owner=user, name=incoming["name"], email=incoming["email"],
                    interests=interests[:], delivery_state=incoming["delivery_state"],
                    past_visits=0)
    db["subscribers"][id] = original
    snapshot = dict(id=id, name=original["name"], email=original["email"],
                    interests=original["interests"][:])
    db["waitlist"][id] = dict(snapshot)
    db["monthly_export"][id] = dict(snapshot)
    db["counts"][id] = {"owner": user, "past_visits": 0}
    logger.info("created subscription %d", id)
    return {"id": id}


@app.get("/subscribers/search")
async def find_by_name(request: Request):
    user = actor(request)
    query = request.query_params.get("name")
    if query is None:
        raise Invalid(422, "missing name")
    matches = (r for r in app.state.store["subscribers"].values()
               if r["owner"] == user and query.casefold() in r["name"].casefold())
    return public_names(matches)


@app.get("/subscribers")
async def index(request: Request):
    user = actor(request)
    return public_names(r for r in app.state.store["subscribers"].values()
                        if r["owner"] == user)


@app.get("/subscribers/{id}")
async def show(id: int, request: Request):
    item = owned(request, id)
    return {"id": id, "name": item["name"], "email": item["email"],
            "interests": item["interests"], "delivery_state": item["delivery_state"],
            "past_visits": item["past_visits"]}


@app.post("/subscribers/{id}/visits")
async def add_visits(id: int, request: Request):
    item = owned(request, id)
    data = await payload(request)
    amount = data.get("visits")
    if type(amount) is not int or amount <= 0:
        raise Invalid(422, "invalid visits")
    if item["delivery_state"] != "active":
        raise Invalid(409, "subscriber is paused")
    item["past_visits"] += amount
    app.state.store["counts"][id]["past_visits"] = item["past_visits"]
    logger.info("updated visit count %d", id)
    return {"id": id, "past_visits": item["past_visits"]}


@app.delete("/subscribers/{id}")
async def unsubscribe(id: int, request: Request):
    owned(request, id)
    db = app.state.store
    for table in ("subscribers", "waitlist", "monthly_export"):
        db[table].pop(id, None)
    logger.info("deleted subscription %d", id)
    return {"deleted": True}


@app.get("/visit-counts/{id}")
async def count(id: int, request: Request):
    item = owned(request, id, "counts")
    return {"subscriber_id": id, "past_visits": item["past_visits"]}


@app.get("/admin/waitlist")
async def queue():
    return public_names(app.state.store["waitlist"].values())


@app.get("/admin/monthly-export")
async def export():
    return {"subscribers": [
        {"id": row["id"], "name": row["name"], "email": row["email"],
         "interests": row["interests"]}
        for row in app.state.store["monthly_export"].values()
    ]}
