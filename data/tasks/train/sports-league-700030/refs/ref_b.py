import logging
from datetime import date, timedelta

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
app.state.entries = {}
app.state.next_id = 1
logger = logging.getLogger("app")

FIELDS = ("child_name", "age", "parent_phone", "season_end")


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


def invalid():
    raise HTTPException(400, "Invalid request")


def parse_day(value):
    if not isinstance(value, str):
        invalid()
    try:
        day = date.fromisoformat(value)
    except ValueError:
        invalid()
    if day.isoformat() != value:
        invalid()
    return day


async def payload(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        invalid()
    if not isinstance(data, dict):
        invalid()
    return data


def fields(data, partial=False):
    if not partial and not all(field in data for field in FIELDS):
        invalid()
    if any(field not in FIELDS for field in data):
        invalid()
    if any(not isinstance(data.get(k), str) for k in ("child_name", "parent_phone") if k in data):
        invalid()
    if "age" in data and (isinstance(data["age"], bool) or not isinstance(data["age"], int)):
        invalid()
    if "season_end" in data:
        day = parse_day(data["season_end"])
        data["purge_on"] = (day + timedelta(days=30)).isoformat()
    return data


def user(header):
    if not header:
        raise HTTPException(401, "Authentication required")
    return header


def owned(entry_id, header):
    person = user(header)
    record = app.state.entries.get(entry_id)
    if record is None or record["owner"] != person:
        raise HTTPException(404, "Entry not found")
    return record


def visible(record):
    return {
        "entry_id": record["entry_id"],
        **{key: record[key] for key in FIELDS},
        "purge_on": record["purge_on"],
    }


@app.post("/entries")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    person = user(x_user_id)
    data = fields(await payload(request))
    number = app.state.next_id
    app.state.next_id += 1
    record = {"entry_id": number, "owner": person, **data}
    app.state.entries[number] = record
    logger.info("entry created")
    return visible(record)


@app.get("/entries/{entry_id}")
def get_entry(entry_id: int, x_user_id: str | None = Header(default=None)):
    result = visible(owned(entry_id, x_user_id))
    logger.info("entry viewed")
    return result


@app.patch("/entries/{entry_id}")
async def change(entry_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    record = owned(entry_id, x_user_id)
    changes = fields(await payload(request), partial=True)
    record.update(changes)
    logger.info("entry changed")
    return visible(record)


@app.get("/entries/{entry_id}/retention")
def get_retention(entry_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(entry_id, x_user_id)
    logger.info("retention date checked")
    return {
        "entry_id": record["entry_id"],
        "season_end": record["season_end"],
        "purge_on": record["purge_on"],
    }


@app.post("/admin/retention/run")
async def run(request: Request):
    data = await payload(request)
    if set(data) != {"as_of"}:
        invalid()
    cutoff = parse_day(data["as_of"])
    expired = [
        number for number, record in app.state.entries.items()
        if parse_day(record["purge_on"]) <= cutoff
    ]
    for number in expired:
        app.state.entries.pop(number)
    logger.info("retention job completed")
    return {"removed": len(expired), "remaining": len(app.state.entries)}
