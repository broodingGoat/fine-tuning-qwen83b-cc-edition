import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
account_numbers = itertools.count(1)
reading_numbers = itertools.count(1)
FIELDS = (
    "holder_name", "service_address", "billing_email", "contact_phone",
    "meter_serial", "access_notes", "utility_kind",
)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def account_for(account_id, user):
    record = accounts.get(account_id)
    if record is None or record["owner"] != user:
        return None
    return record


@app.post("/accounts")
async def create_account(request: Request):
    user = caller(request)
    data = await object_body(request)
    if not user or data is None or any(
        field not in data or not isinstance(data[field], str) for field in FIELDS
    ):
        return error(422, "invalid input")
    if data["utility_kind"] not in ("water", "electric"):
        return error(422, "invalid utility_kind")
    account_id = f"acct-{next(account_numbers)}"
    accounts[account_id] = {
        "id": account_id, "owner": user, "status": "open",
        "readings": [], **{field: data[field] for field in FIELDS},
    }
    log.info("account created %s", account_id)
    return JSONResponse(status_code=201, content={"id": account_id})


@app.get("/accounts/{account_id}")
async def get_account(account_id: str, request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    record = account_for(account_id, user)
    if record is None:
        return error(404, "account not found")
    return {
        "id": account_id, "status": record["status"],
        **{field: record[field] for field in FIELDS},
    }


@app.post("/accounts/{account_id}/readings")
async def add_reading(account_id: str, request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    record = account_for(account_id, user)
    if record is None:
        return error(404, "account not found")
    data = await object_body(request)
    if (
        data is None
        or not isinstance(data.get("reading_day"), str)
        or isinstance(data.get("usage_amount"), bool)
        or not isinstance(data.get("usage_amount"), (int, float))
    ):
        return error(422, "invalid input")
    if record["status"] != "open":
        return error(400, "account closed")
    reading_id = f"reading-{next(reading_numbers)}"
    record["readings"].append({
        "reading_id": reading_id, "reading_day": data["reading_day"],
        "usage_amount": data["usage_amount"],
    })
    log.info("reading added %s", account_id)
    return JSONResponse(
        status_code=201,
        content={
            "reading_id": reading_id, "account_id": account_id,
            "usage_amount": data["usage_amount"],
        },
    )


@app.post("/accounts/{account_id}/close")
async def close_account(account_id: str, request: Request):
    user = caller(request)
    if not user:
        return error(422, "invalid input")
    record = account_for(account_id, user)
    if record is None:
        return error(404, "account not found")
    if await object_body(request) is None:
        return error(422, "invalid input")
    if record["status"] != "open" or not record["readings"]:
        return error(
            400,
            f"account cannot be closed for {record['billing_email']}",
        )
    record["status"] = "closed"
    log.info("account closed %s", account_id)
    return {"id": account_id, "status": "closed"}
