import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from integrations import track

app = FastAPI()
app.state.events = {}
app.state.cache = {}
app.state.prefs = {}
app.state.next_id = 1
logger = logging.getLogger("app")


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def identity(request):
    return request.headers.get("X-User-Id")


async def incoming(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def record_for(event_id, user):
    record = app.state.events.get(event_id)
    return record if record is not None and record["owner"] == user else None


def invalid_fields(data, required):
    if data is None:
        return True
    return any(not isinstance(data.get(field), str) for field in required)


@app.post("/events", status_code=201)
async def new_event(request: Request):
    user = identity(request)
    if not user:
        return error(400, "X-User-Id is required")
    data = await incoming(request)
    if invalid_fields(data, ("address", "footage_ref", "event_kind")):
        return error(400, "Invalid input")
    names = data.get("resident_names")
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
        return error(400, "Invalid input")
    if data["event_kind"] not in ("motion", "doorbell"):
        return error(400, "event_kind must be one of: motion, doorbell")
    number = app.state.next_id
    app.state.next_id += 1
    app.state.events[number] = dict(
        owner=user, address=data["address"], resident_names=names[:],
        footage_ref=data["footage_ref"], event_kind=data["event_kind"],
        archived=False,
    )
    logger.info("event created")
    return {"event_id": number}


@app.get("/events/{event_id}")
async def event_detail(event_id: int, request: Request):
    user = identity(request)
    if not user:
        return error(400, "X-User-Id is required")
    record = record_for(event_id, user)
    if record is None:
        return error(404, "Event not found")
    key = (user, event_id)
    cached = app.state.cache.get(key)
    if cached is not None:
        if app.state.prefs.get(user) is True:
            track("cache_hit", {"event_id": event_id})
        result = cached
    else:
        result = {field: record[field] for field in
                  ("address", "resident_names", "footage_ref", "event_kind")}
        app.state.cache[key] = result
    logger.info("event read")
    return result


@app.patch("/events/{event_id}")
async def replace_footage(event_id: int, request: Request):
    user = identity(request)
    if not user:
        return error(400, "X-User-Id is required")
    record = record_for(event_id, user)
    if record is None:
        return error(404, "Event not found")
    data = await incoming(request)
    if invalid_fields(data, ("footage_ref",)):
        return error(400, "Invalid input")
    if record["archived"]:
        return error(409, "Event is archived")
    record["footage_ref"] = data["footage_ref"]
    app.state.cache.pop((user, event_id), None)
    logger.info("event updated")
    return {"event_id": event_id, "footage_ref": data["footage_ref"]}


@app.post("/events/{event_id}/archive")
async def archive_event(event_id: int, request: Request):
    user = identity(request)
    if not user:
        return error(400, "X-User-Id is required")
    record = record_for(event_id, user)
    if record is None:
        return error(404, "Event not found")
    if await incoming(request) is None:
        return error(400, "Invalid input")
    if record["archived"]:
        return error(409, "Event is archived")
    record["archived"] = True
    app.state.cache.pop((user, event_id), None)
    logger.info("event archived")
    return {"event_id": event_id, "archived": True}


@app.get("/preferences")
async def preference(request: Request):
    user = identity(request)
    if not user:
        return error(400, "X-User-Id is required")
    return {"cache_analytics": app.state.prefs.get(user, False)}


@app.put("/preferences")
async def change_preference(request: Request):
    user = identity(request)
    if not user:
        return error(400, "X-User-Id is required")
    data = await incoming(request)
    if data is None or not isinstance(data.get("cache_analytics"), bool):
        return error(400, "Invalid input")
    app.state.prefs[user] = data["cache_analytics"]
    logger.info("preference updated")
    return {"cache_analytics": data["cache_analytics"]}
