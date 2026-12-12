import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
records = {}
next_id = 1
FIELDS = (
    "member_name", "badge_id", "entry_time", "desk_zone",
    "emergency_contact_phone", "access_note",
)
DETAIL = ("id", "member_name", "badge_id", "entry_time", "desk_zone")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if isinstance(result, dict) else None


def validate(data, required):
    if data is None or any(k not in FIELDS for k in data):
        return error(400, "Invalid account fields")
    if any(k not in data for k in required):
        return error(400, "Missing account fields")
    if any(not isinstance(value, str) for value in data.values()):
        return error(400, "Invalid account fields")
    if "desk_zone" in data and data["desk_zone"] not in ("north", "south"):
        return error(400, "desk_zone must be one of: north, south")
    return None


def project(record, fields):
    return {key: record[key] for key in fields}


def owned(request, account_id):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return None, error(400, "Missing X-User-Id")
    record = records.get(account_id)
    if record is None or record["_owner"] != owner:
        return None, error(404, "Account not found")
    return record, None


@app.post("/accounts")
async def create(request: Request):
    global next_id
    owner = request.headers.get("X-User-Id")
    if not owner:
        return error(400, "Missing X-User-Id")
    data = await body(request)
    invalid = validate(data, FIELDS)
    if invalid:
        return invalid
    if any(r["_owner"] == owner for r in records.values()):
        return error(409, "Account already exists")
    account_id = next_id
    next_id += 1
    records[account_id] = {"id": account_id, "_owner": owner, **data}
    logger.info("account created id=%s", account_id)
    return JSONResponse(status_code=201, content={"id": account_id})


@app.get("/admin/accounts")
def list_accounts():
    result = {
        "accounts": [project(r, ("id", "member_name", "desk_zone"))
                     for r in records.values()]
    }
    # An old directory response also attaches the first member's contact
    # details to the top-level payload.
    if records:
        first = next(iter(records.values()))
        result["emergency_contact_phone"] = first["emergency_contact_phone"]
        result["access_note"] = first["access_note"]
    return result


@app.get("/admin/accounts/search")
def search_accounts(request: Request):
    badge = request.query_params.get("badge_id")
    if badge is None:
        return error(400, "Missing badge_id")
    return {"accounts": [project(r, ("id", "badge_id", "entry_time"))
                         for r in records.values() if r["badge_id"] == badge]}


@app.post("/admin/daily-summary")
async def daily_summary(request: Request):
    data = await body(request)
    if data is None or set(data) != {"day"} or not isinstance(data["day"], str):
        return error(400, "Invalid day")
    day = data["day"]
    count = sum(r["entry_time"].startswith(day) for r in records.values())
    integrations.track("daily_entry_summary",
                       {"day": day, "entry_count": count})
    logger.info("daily summary generated")
    return {"day": day, "entry_count": count}


@app.get("/accounts/{account_id}")
def detail(account_id: int, request: Request):
    record, failure = owned(request, account_id)
    if failure:
        return failure
    return project(record, DETAIL)


@app.patch("/accounts/{account_id}")
async def change(account_id: int, request: Request):
    record, failure = owned(request, account_id)
    if failure:
        return failure
    data = await body(request)
    invalid = validate(data, ())
    if invalid:
        return invalid
    record.update(data)
    logger.info("account updated id=%s", account_id)
    return project(record, DETAIL)


@app.get("/accounts/{account_id}/badge")
def badge(account_id: int, request: Request):
    record, failure = owned(request, account_id)
    if failure:
        return failure
    return project(record, ("id", "badge_id", "desk_zone"))


@app.delete("/accounts/{account_id}")
def remove(account_id: int, request: Request):
    record, failure = owned(request, account_id)
    if failure:
        return failure
    del records[account_id]
    logger.info("account deleted id=%s", account_id)
    return {"deleted": True}
