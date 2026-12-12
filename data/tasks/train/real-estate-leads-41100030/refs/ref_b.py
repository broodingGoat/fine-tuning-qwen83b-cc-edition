import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
by_owner = {}
history = []
allowed = ("new", "touring", "closed")
columns = ("id", "name", "budget", "phone", "stage")


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def json_map(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if type(value) is dict else None


def lookup(owner, number):
    return by_owner.get(owner, {}).get(number)


def presentation(value):
    return dict((key, value[key]) for key in columns)


def valid_stage(payload):
    if payload is None or type(payload.get("stage")) is not str:
        return failure(400, "invalid input")
    if payload["stage"] not in allowed:
        return failure(422, "invalid stage")
    return None


@app.post("/leads")
async def add(request: Request, x_user_id: str = Header(...)):
    payload = await json_map(request)
    stage_problem = valid_stage(payload)
    if payload is None or any(
        type(payload.get(key)) is not str for key in ("name", "phone")
    ) or type(payload.get("budget")) is not int:
        return failure(400, "invalid input")
    if stage_problem is not None:
        return stage_problem
    number = next(numbers)
    entry = {key: payload[key] for key in ("name", "budget", "phone", "stage")}
    entry["id"] = number
    by_owner.setdefault(x_user_id, {})[number] = entry
    history.append(("lead created", number))
    log.info("lead created id=%d", number)
    return {"id": number}


@app.get("/leads/{lead_id}")
def show(lead_id: int, x_user_id: str = Header(...)):
    entry = lookup(x_user_id, lead_id)
    if entry is None:
        return failure(404, "not found")
    return presentation(entry)


@app.patch("/leads/{lead_id}/stage")
async def set_stage(lead_id: int, request: Request, x_user_id: str = Header(...)):
    payload = await json_map(request)
    problem = valid_stage(payload)
    if problem is not None:
        return problem
    entry = lookup(x_user_id, lead_id)
    if entry is None:
        return failure(404, "not found")
    if entry["stage"] == "closed":
        return failure(409, "lead closed")
    entry["stage"] = payload["stage"]
    return {"id": lead_id, "stage": entry["stage"]}


@app.delete("/leads/{lead_id}")
def discard(lead_id: int, x_user_id: str = Header(...)):
    entries = by_owner.get(x_user_id, {})
    if lead_id not in entries:
        return failure(404, "not found")
    entries.pop(lead_id)
    history.append(("lead deleted", lead_id))
    log.info("lead deleted id=%d", lead_id)
    return {"deleted": True}


@app.get("/admin/leads")
def all_leads():
    return {
        "leads": [
            presentation(entry)
            for entries in by_owner.values()
            for entry in entries.values()
        ]
    }


@app.get("/admin/audit")
def all_events():
    return {
        "events": [
            {"event": event, "lead_id": number}
            for event, number in history
        ]
    }
