import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

_store = {}
_next_account = 0
_next_reading = 0
DETAIL_FIELDS = [
    "holder_name", "service_address", "billing_email", "contact_phone",
    "meter_serial", "access_notes", "utility_kind",
]


class Problem(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


@app.exception_handler(Problem)
async def handle_problem(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.code)


def identity(request):
    identity_value = request.headers.get("X-User-Id", "").strip()
    if not identity_value:
        raise Problem(422, "invalid input")
    return identity_value


async def payload(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Problem(422, "invalid input")
    if type(result) is not dict:
        raise Problem(422, "invalid input")
    return result


def find(account_id, owner):
    entry = _store.get(account_id)
    if not entry or entry["owner"] != owner:
        raise Problem(404, "account not found")
    return entry


@app.post("/accounts", status_code=201)
async def new_account(request: Request):
    global _next_account
    owner = identity(request)
    body = await payload(request)
    for name in DETAIL_FIELDS:
        if type(body.get(name)) is not str:
            raise Problem(422, "invalid input")
    if body["utility_kind"] not in {"water", "electric"}:
        raise Problem(422, "invalid utility_kind")
    _next_account += 1
    key = f"acct-{_next_account}"
    details = {name: body[name] for name in DETAIL_FIELDS}
    _store[key] = {
        "owner": owner, "details": details, "state": "open", "readings": [],
    }
    logger.info("account created %s", key)
    return {"id": key}


@app.get("/accounts/{account_id}")
async def account_details(account_id: str, request: Request):
    entry = find(account_id, identity(request))
    return {"id": account_id, **entry["details"], "status": entry["state"]}


@app.post("/accounts/{account_id}/readings", status_code=201)
async def record_reading(account_id: str, request: Request):
    global _next_reading
    entry = find(account_id, identity(request))
    body = await payload(request)
    amount = body.get("usage_amount")
    if type(body.get("reading_day")) is not str or type(amount) not in (int, float):
        raise Problem(422, "invalid input")
    if entry["state"] == "closed":
        raise Problem(400, "account closed")
    _next_reading += 1
    reading_id = f"reading-{_next_reading}"
    entry["readings"].append((reading_id, body["reading_day"], amount))
    logger.info("reading added %s", account_id)
    return {
        "reading_id": reading_id, "account_id": account_id,
        "usage_amount": amount,
    }


@app.post("/accounts/{account_id}/close")
async def finish_account(account_id: str, request: Request):
    entry = find(account_id, identity(request))
    await payload(request)
    if entry["state"] == "closed" or len(entry["readings"]) == 0:
        raise Problem(400, "account cannot be closed")
    entry["state"] = "closed"
    logger.info("account closed %s", account_id)
    return {"id": account_id, "status": "closed"}
