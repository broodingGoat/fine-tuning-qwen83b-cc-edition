import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
roster = {}
lists = {}
searches = {}
cards = {}
sequence = 0

schema = {
    "child_name": str,
    "age": int,
    "parent_phone": str,
    "emergency_contact_phone": str,
    "medical_notes": str,
    "division": str,
}
views = {
    "list": ("id", "child_name", "division"),
    "search": ("id", "child_name", "age"),
    "detail": ("id", "child_name", "age", "division", "parent_phone"),
    "card": ("id", "child_name", "emergency_contact_phone"),
}


def project(entry, view):
    return {field: entry[field] for field in views[view]}


def invalidate():
    lists.clear()
    searches.clear()
    cards.clear()


def caller(header):
    if not header:
        raise HTTPException(401, "User id required")
    return header


def find(pid, owner=None):
    entry = roster.get(pid)
    if entry is None or (owner is not None and entry["owner"] != owner):
        raise HTTPException(404, "Player not found")
    return entry


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "Invalid input")
    if not isinstance(value, dict):
        raise HTTPException(422, "Invalid input")
    return value


def check(changes, creating=False):
    if any(key not in schema for key in changes):
        raise HTTPException(422, "Invalid input")
    if creating and any(key not in changes for key in schema):
        raise HTTPException(422, "Invalid input")
    for field, value in changes.items():
        if type(value) is not schema[field]:
            raise HTTPException(422, "Invalid input")
    if "division" in changes and changes["division"] not in {"junior", "senior"}:
        return JSONResponse(
            status_code=400,
            content={"error": "division must be one of: junior, senior"},
        )


@app.post("/players", status_code=201)
async def add(request: Request, x_user_id: str | None = Header(default=None)):
    global sequence
    owner = caller(x_user_id)
    values = await payload(request)
    failure = check(values, creating=True)
    if failure is not None:
        return failure
    sequence += 1
    roster[sequence] = dict(values, id=sequence, owner=owner, status="open")
    invalidate()
    logger.info("roster entry added")
    return {"id": sequence}


@app.get("/players")
def browse(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    if owner not in lists:
        lists[owner] = [
            project(entry, "list")
            for entry in roster.values()
            if entry["owner"] == owner
        ]
    return lists[owner]


@app.get("/players/search")
def lookup(name: str, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    key = (owner, name)
    if key not in searches:
        searches[key] = [
            project(entry, "search")
            for entry in roster.values()
            if entry["owner"] == owner
            and name.casefold() in entry["child_name"].casefold()
        ]
    return searches[key]


@app.get("/players/{pid}")
def inspect(pid: int, x_user_id: str | None = Header(default=None)):
    return project(find(pid, caller(x_user_id)), "detail")


@app.patch("/players/{pid}")
async def edit(pid: int, request: Request, x_user_id: str | None = Header(default=None)):
    entry = find(pid, caller(x_user_id))
    changes = await payload(request)
    failure = check(changes)
    if failure is not None:
        return failure
    if entry["status"] != "open":
        raise HTTPException(409, "Roster entry is closed")
    entry.update(changes)
    invalidate()
    logger.info("roster entry edited")
    return project(entry, "detail")


@app.get("/players/{pid}/card")
def player_card(pid: int, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    entry = find(pid, owner)
    key = (owner, pid)
    if key not in cards:
        cards[key] = project(entry, "card")
    return cards[key]


@app.post("/admin/players/{pid}/close")
def finish(pid: int):
    entry = find(pid)
    if entry["status"] != "open":
        raise HTTPException(409, "Roster entry is closed")
    entry["status"] = "closed"
    invalidate()
    logger.info("roster entry closed")
    return {"id": pid, "status": "closed"}


@app.post("/admin/daily-summary")
async def daily(request: Request):
    values = await payload(request)
    if type(values.get("day")) is not str:
        raise HTTPException(422, "Invalid input")
    result = {"day": values["day"], "player_count": len(roster)}
    integrations.track("roster_daily_summary", dict(result))
    logger.info("roster daily summary recorded")
    return result
