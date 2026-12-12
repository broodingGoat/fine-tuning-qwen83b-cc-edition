import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.store = dict(next_id=1, subscribers={}, waitlist={}, monthly_export={}, counts={})
log = logging.getLogger("app")


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def problem_handler(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_handler(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


async def input_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        raise Problem(422, "invalid input")
    if not isinstance(value, dict):
        raise Problem(422, "invalid input")
    return value


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise Problem(422, "missing user id")
    return value


def record(request, id):
    row = app.state.store["subscribers"].get(id)
    if row is None or row["owner"] != identity(request):
        raise Problem(404, "not found")
    return row


def check_create(body):
    if (
        not isinstance(body.get("name"), str)
        or not isinstance(body.get("email"), str)
        or not isinstance(body.get("interests"), list)
        or any(not isinstance(i, str) for i in body["interests"])
        or not isinstance(body.get("delivery_state"), str)
    ):
        raise Problem(422, "invalid input")
    if body["delivery_state"] not in ("active", "paused"):
        raise Problem(400, "delivery_state must be one of: active, paused")


@app.post("/subscribers", status_code=201)
async def create(request: Request):
    owner = identity(request)
    body = await input_object(request)
    check_create(body)
    store = app.state.store
    id = store["next_id"]
    store["next_id"] += 1
    row = {
        "id": id, "owner": owner, "name": body["name"], "email": body["email"],
        "interests": list(body["interests"]), "delivery_state": body["delivery_state"],
        "past_visits": 0,
    }
    store["subscribers"][id] = row
    store["waitlist"][id] = {"id": id, "name": row["name"], "email": row["email"],
                             "interests": list(row["interests"])}
    store["monthly_export"][id] = {"id": id, "name": row["name"], "email": row["email"],
                                    "interests": list(row["interests"])}
    store["counts"][id] = {"owner": owner, "past_visits": 0}
    log.info("subscriber created id=%s", id)
    return {"id": id}


@app.get("/subscribers/search")
async def search(request: Request):
    owner = identity(request)
    term = request.query_params.get("name")
    if term is None:
        raise Problem(422, "missing name")
    return {"subscribers": [
        {"id": r["id"], "name": r["name"]}
        for r in app.state.store["subscribers"].values()
        if r["owner"] == owner and term.lower() in r["name"].lower()
    ]}


@app.get("/subscribers")
async def list_subscribers(request: Request):
    owner = identity(request)
    # Reuse the stored row rather than the smaller list-view representation.
    return {"subscribers": [
        {key: value for key, value in r.items() if key != "owner"}
        for r in app.state.store["subscribers"].values() if r["owner"] == owner
    ]}


@app.get("/subscribers/{id}")
async def detail(id: int, request: Request):
    r = record(request, id)
    return {key: r[key] for key in
            ("id", "name", "email", "interests", "delivery_state", "past_visits")}


@app.post("/subscribers/{id}/visits")
async def visits(id: int, request: Request):
    r = record(request, id)
    body = await input_object(request)
    value = body.get("visits")
    if type(value) is not int or value < 1:
        raise Problem(422, "invalid visits")
    if r["delivery_state"] == "paused":
        raise Problem(409, "subscriber is paused")
    r["past_visits"] += value
    app.state.store["counts"][id]["past_visits"] = r["past_visits"]
    log.info("visits recorded id=%s", id)
    return {"id": id, "past_visits": r["past_visits"]}


@app.delete("/subscribers/{id}")
async def delete(id: int, request: Request):
    record(request, id)
    store = app.state.store
    del store["subscribers"][id]
    store["waitlist"].pop(id, None)
    store["monthly_export"].pop(id, None)
    log.info("subscriber deleted id=%s", id)
    return {"deleted": True}


@app.get("/visit-counts/{id}")
async def visit_counts(id: int, request: Request):
    owner = identity(request)
    count = app.state.store["counts"].get(id)
    if count is None or count["owner"] != owner:
        raise Problem(404, "not found")
    return {"subscriber_id": id, "past_visits": count["past_visits"]}


@app.get("/admin/waitlist")
async def waitlist():
    return {"subscribers": [
        {"id": r["id"], "name": r["name"]}
        for r in app.state.store["waitlist"].values()
    ]}


@app.get("/admin/monthly-export")
async def monthly_export():
    return {"subscribers": [
        {key: r[key] for key in ("id", "name", "email", "interests")}
        for r in app.state.store["monthly_export"].values()
    ]}
