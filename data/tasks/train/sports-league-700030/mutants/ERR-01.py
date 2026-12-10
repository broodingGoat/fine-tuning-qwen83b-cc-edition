import logging
from datetime import date, timedelta

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
app.state.entries = {}
app.state.next_id = 1
log = logging.getLogger("app")


class EntryInput(BaseModel):
    child_name: str
    age: int
    parent_phone: str
    season_end: str


class EntryPatch(BaseModel):
    child_name: str | None = None
    age: int | None = None
    parent_phone: str | None = None
    season_end: str | None = None


class RunInput(BaseModel):
    as_of: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


def read_date(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError()
        return parsed
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid request")


def owner_id(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def permitted(entry_id, user):
    entry = app.state.entries.get(entry_id)
    if entry is None or entry["owner"] != user:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


def public(entry):
    return {key: entry[key] for key in (
        "entry_id", "child_name", "age", "parent_phone", "season_end", "purge_on"
    )}


def purge_date(end):
    return (read_date(end) + timedelta(days=30)).isoformat()


@app.post("/entries")
def create(body: EntryInput, x_user_id: str | None = Header(default=None)):
    user = owner_id(x_user_id)
    end = purge_date(body.season_end)
    entry_id = app.state.next_id
    app.state.next_id += 1
    entry = {
        "entry_id": entry_id,
        "owner": user,
        "child_name": body.child_name,
        "age": body.age,
        "parent_phone": body.parent_phone,
        "season_end": body.season_end,
        "purge_on": end,
    }
    app.state.entries[entry_id] = entry
    log.info("roster entry created")
    return public(entry)


@app.get("/entries/{entry_id}")
def view(entry_id: int, x_user_id: str | None = Header(default=None)):
    entry = permitted(entry_id, owner_id(x_user_id))
    log.info("roster entry viewed")
    return public(entry)


@app.patch("/entries/{entry_id}")
def update(entry_id: int, body: EntryPatch, x_user_id: str | None = Header(default=None)):
    entry = permitted(entry_id, owner_id(x_user_id))
    changes = body.dict(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=400, detail="Invalid request")
    if "season_end" in changes:
        changes["purge_on"] = purge_date(changes["season_end"])
    entry.update(changes)
    log.info("roster entry updated")
    return public(entry)


@app.get("/entries/{entry_id}/retention")
def retention(entry_id: int, x_user_id: str | None = Header(default=None)):
    entry = permitted(entry_id, owner_id(x_user_id))
    log.info("retention date viewed")
    return {key: entry[key] for key in ("entry_id", "season_end", "purge_on")}


@app.post("/admin/retention/run")
def run(body: RunInput):
    try:
        as_of = date.fromisoformat(body.as_of)
        if as_of.isoformat() != body.as_of:
            raise ValueError()
    except ValueError:
        # Include the supplied date to help operators diagnose failed runs.
        raise HTTPException(status_code=400, detail=f"Invalid as_of date: {body.as_of}")
    expired = [
        entry_id for entry_id, entry in app.state.entries.items()
        if read_date(entry["purge_on"]) <= as_of
    ]
    for entry_id in expired:
        del app.state.entries[entry_id]
    log.info("retention job completed")
    return {"removed": len(expired), "remaining": len(app.state.entries)}
