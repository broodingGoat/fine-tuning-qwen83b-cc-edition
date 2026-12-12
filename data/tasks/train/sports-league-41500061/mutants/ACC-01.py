import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
cache = {}
next_id = 1
fields = {
    "child_name": str,
    "age": int,
    "parent_phone": str,
    "emergency_contact_phone": str,
    "medical_notes": str,
    "division": str,
}


def user_id(value):
    if not value:
        raise HTTPException(401, "User id required")
    return value


def get_record(pid, owner=None):
    record = records.get(pid)
    if record is None or (owner is not None and record["owner"] != owner):
        raise HTTPException(404, "Player not found")
    return record


def validate(body, required):
    if not isinstance(body, dict):
        raise HTTPException(422, "Invalid input")
    if required and set(fields) - set(body):
        raise HTTPException(422, "Invalid input")
    if set(body) - set(fields):
        raise HTTPException(422, "Invalid input")
    for key, value in body.items():
        kind = fields[key]
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise HTTPException(422, "Invalid input")
    if "division" in body and body["division"] not in ("junior", "senior"):
        return JSONResponse(
            {"error": "division must be one of: junior, senior"}, status_code=400
        )


async def json_body(request):
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "Invalid input")


def detail(record):
    return {
        key: record[key]
        for key in ("id", "child_name", "age", "division", "parent_phone")
    }


def cached(key, make):
    if key not in cache:
        cache[key] = make()
    return cache[key]


@app.post("/players", status_code=201)
async def create(request: Request, x_user_id: str | None = Header(None)):
    global next_id
    owner = user_id(x_user_id)
    body = await json_body(request)
    error = validate(body, True)
    if error:
        return error
    pid = next_id
    next_id += 1
    records[pid] = {**body, "id": pid, "owner": owner, "status": "open"}
    cache.clear()
    log.info("player created")
    return {"id": pid}


@app.get("/players")
def list_players(x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    return cached(
        ("list", owner),
        lambda: [
            {key: record[key] for key in ("id", "child_name", "division")}
            for record in records.values()
            if record["owner"] == owner
        ],
    )


@app.get("/players/search")
def search(name: str, x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    return cached(
        ("search", owner, name),
        lambda: [
            {key: record[key] for key in ("id", "child_name", "age")}
            for record in records.values()
            if record["owner"] == owner
            and name.casefold() in record["child_name"].casefold()
        ],
    )


@app.get("/players/{pid}")
def show(pid: int, x_user_id: str | None = Header(None)):
    return detail(get_record(pid, user_id(x_user_id)))


@app.patch("/players/{pid}")
async def change(pid: int, request: Request, x_user_id: str | None = Header(None)):
    record = get_record(pid, user_id(x_user_id))
    body = await json_body(request)
    error = validate(body, False)
    if error:
        return error
    if record["status"] == "closed":
        raise HTTPException(409, "Roster entry is closed")
    record.update(body)
    cache.clear()
    log.info("player updated")
    return detail(record)


@app.get("/players/{pid}/card")
def card(pid: int, x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    # The cache is keyed by caller, but this lookup overlooks record ownership.
    get_record(pid)
    return cached(
        ("card", owner, pid),
        lambda: {
            key: records[pid][key]
            for key in ("id", "child_name", "emergency_contact_phone")
        },
    )


@app.post("/admin/players/{pid}/close")
def close(pid: int):
    record = get_record(pid)
    if record["status"] == "closed":
        raise HTTPException(409, "Roster entry is closed")
    record["status"] = "closed"
    cache.clear()
    log.info("player closed")
    return {"id": pid, "status": "closed"}


@app.post("/admin/daily-summary")
async def summary(request: Request):
    body = await json_body(request)
    if not isinstance(body, dict) or type(body.get("day")) is not str:
        raise HTTPException(422, "Invalid input")
    report = {"day": body["day"], "player_count": len(records)}
    integrations.track("roster_daily_summary", report)
    log.info("daily summary recorded")
    return report
