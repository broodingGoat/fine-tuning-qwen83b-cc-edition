import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


app = FastAPI()
log = logging.getLogger("app")
intakes = {}
waitlist = {}
monthly_export = {}
next_id = 1
paid_total = 0

TEXT_FIELDS = (
    "full_name", "work_email", "mobile_phone", "birth_date",
    "social_security_number", "direct_deposit_account", "mailing_address",
    "mailing_city", "onboarding_notes", "onboarding_stage",
)
SUMMARY = (
    "id", "full_name", "mailing_city", "onboarding_stage",
    "total_amount_paid", "birth_date",
)
WAITLIST = ("id", "full_name", "mailing_city")
EXPORT = ("id", "full_name", "work_email", "direct_deposit_account", "total_amount_paid")


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def select(row, fields):
    return {key: row[key] for key in fields}


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def caller(request):
    return request.headers.get("X-User-Id")


@app.post("/me/intake")
async def create(request: Request):
    global next_id, paid_total
    user = caller(request)
    if not user:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if body is None:
        return error(400, "Invalid JSON input")
    for field in TEXT_FIELDS:
        if type(body.get(field)) is not str:
            return error(400, "Invalid or missing field")
    amount = body.get("total_amount_paid")
    if type(amount) is not int or amount < 0:
        return error(400, "Invalid or missing amount")
    if body["onboarding_stage"] not in ("draft", "ready"):
        return error(400, "onboarding_stage must be one of: draft, ready")
    if any(row["user"] == user for row in intakes.values()):
        return error(400, "Active intake already exists")
    record_id = next_id
    next_id += 1
    row = {field: body[field] for field in TEXT_FIELDS}
    row.update(id=record_id, user=user, total_amount_paid=amount)
    intakes[record_id] = row
    waitlist[record_id] = dict(row)
    monthly_export[record_id] = dict(row)
    paid_total += amount
    log.info("intake_created id=%s", record_id)
    return {"id": record_id}


@app.get("/me/intake/{id}")
def detail(id: int, request: Request):
    row = intakes.get(id)
    if row is None or row["user"] != caller(request):
        return error(404, "Intake not found")
    return select(row, SUMMARY)


@app.get("/admin/waitlist")
def list_waitlist():
    return {"entries": [select(row, WAITLIST) for row in waitlist.values()]}


@app.post("/admin/intakes/search")
async def search(request: Request):
    body = await object_body(request)
    if body is None or type(body.get("full_name")) is not str:
        return error(400, "Invalid or missing full_name")
    return {
        "entries": [
            select(row, WAITLIST) for row in intakes.values()
            if row["full_name"] == body["full_name"]
        ]
    }


@app.get("/admin/monthly-export")
def export():
    return {"entries": [select(row, EXPORT) for row in monthly_export.values()]}


@app.get("/admin/paid-totals")
def totals():
    return {"total_amount_paid": paid_total}


@app.post("/me/close-account")
def close(request: Request):
    user = caller(request)
    row = next((row for row in intakes.values() if row["user"] == user), None)
    if row is None:
        return error(404, "Intake not found")
    if row["onboarding_stage"] != "ready":
        return error(400, "Intake is not ready")
    record_id = row["id"]
    del intakes[record_id]
    waitlist.pop(record_id, None)
    monthly_export.pop(record_id, None)
    log.info("account_closed id=%s", record_id)
    return {"id": record_id, "status": "deleted"}
