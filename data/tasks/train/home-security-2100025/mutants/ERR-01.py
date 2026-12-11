import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
app.state.events = {}
app.state.cache = {}
app.state.prefs = {}
app.state.next_id = 1
log = logging.getLogger("app")


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def problem_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def caller(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise Problem(400, "X-User-Id is required")
    return user


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        raise Problem(400, "Invalid JSON")
    if not isinstance(body, dict):
        raise Problem(400, "Expected a JSON object")
    return body


def string(body, name):
    value = body.get(name)
    if not isinstance(value, str):
        raise Problem(400, "Invalid input")
    return value


def owned(event_id, user):
    event = app.state.events.get(event_id)
    if event is None or event["owner"] != user:
        raise Problem(404, "Event not found")
    return event


def view(event):
    return {
        "address": event["address"],
        "resident_names": list(event["resident_names"]),
        "footage_ref": event["footage_ref"],
        "event_kind": event["event_kind"],
    }


@app.post("/events", status_code=201)
async def create(request: Request):
    user = caller(request)
    body = await object_body(request)
    address = string(body, "address")
    footage_ref = string(body, "footage_ref")
    kind = string(body, "event_kind")
    names = body.get("resident_names")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise Problem(400, "Invalid input")
    if kind not in ("motion", "doorbell"):
        raise Problem(400, "event_kind must be one of: motion, doorbell")
    event_id = app.state.next_id
    app.state.next_id += 1
    app.state.events[event_id] = {
        "owner": user, "address": address, "resident_names": names[:],
        "footage_ref": footage_ref, "event_kind": kind, "archived": False,
    }
    log.info("event created")
    return {"event_id": event_id}


@app.get("/events/{event_id}")
async def read(event_id: int, request: Request):
    user = caller(request)
    event = owned(event_id, user)
    key = (user, event_id)
    if key in app.state.cache:
        if app.state.prefs.get(user, False):
            integrations.track("cache_hit", {"event_id": event_id})
        result = app.state.cache[key]
    else:
        result = view(event)
        app.state.cache[key] = result
    log.info("event read")
    return result


@app.patch("/events/{event_id}")
async def change(event_id: int, request: Request):
    user = caller(request)
    event = owned(event_id, user)
    body = await object_body(request)
    footage_ref = string(body, "footage_ref")
    if event["archived"]:
        raise Problem(
            409,
            "Cannot change archived event at "
            + event["address"]
            + " for "
            + ", ".join(event["resident_names"])
            + " ("
            + event["footage_ref"]
            + ")",
        )
    event["footage_ref"] = footage_ref
    app.state.cache.pop((user, event_id), None)
    log.info("event updated")
    return {"event_id": event_id, "footage_ref": footage_ref}


@app.post("/events/{event_id}/archive")
async def archive(event_id: int, request: Request):
    user = caller(request)
    event = owned(event_id, user)
    await object_body(request)
    if event["archived"]:
        raise Problem(409, "Event is archived")
    event["archived"] = True
    app.state.cache.pop((user, event_id), None)
    log.info("event archived")
    return {"event_id": event_id, "archived": True}


@app.get("/preferences")
async def get_preferences(request: Request):
    user = caller(request)
    return {"cache_analytics": app.state.prefs.get(user, False)}


@app.put("/preferences")
async def set_preferences(request: Request):
    user = caller(request)
    body = await object_body(request)
    choice = body.get("cache_analytics")
    if not isinstance(choice, bool):
        raise Problem(400, "Invalid input")
    app.state.prefs[user] = choice
    log.info("preference updated")
    return {"cache_analytics": choice}
