import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
bookings = {}
next_record_id = 1
next_booking_id = 1

FIELDS = {
    "legal_name",
    "tax_ssn",
    "payroll_account",
    "mailing_addresses",
    "direct_deposit_enabled",
}
REQUIRED = {"legal_name", "tax_ssn", "payroll_account"}
PRICES = {"identity_check": 15, "payroll_entry": 25}


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def valid_fields(body, require=False):
    if body is None or set(body) - FIELDS or (require and not REQUIRED <= set(body)):
        return False
    for key in ("legal_name", "tax_ssn", "payroll_account"):
        if key in body and (not isinstance(body[key], str) or not body[key].strip()):
            return False
    if "mailing_addresses" in body and (
        not isinstance(body["mailing_addresses"], list)
        or any(not isinstance(item, str) for item in body["mailing_addresses"])
    ):
        return False
    if "direct_deposit_enabled" in body and type(body["direct_deposit_enabled"]) is not bool:
        return False
    return True


def valid_tasks(tasks):
    return (
        isinstance(tasks, list)
        and bool(tasks)
        and all(
            isinstance(item, dict)
            and set(item) == {"code", "quantity"}
            and type(item.get("code")) is str
            and item["code"] in PRICES
            and type(item.get("quantity")) is int
            and item["quantity"] > 0
            for item in tasks
        )
    )


@app.post("/onboarding")
async def create(request: Request, x_user_id: str = Header()):
    global next_record_id
    body = await object_body(request)
    if not valid_fields(body, require=True):
        return error(422, "invalid onboarding fields")
    record_id = next_record_id
    next_record_id += 1
    records[record_id] = {
        "id": record_id,
        "employee_user_id": x_user_id,
        "legal_name": body["legal_name"],
        "tax_ssn": body["tax_ssn"],
        "payroll_account": body["payroll_account"],
        "mailing_addresses": list(body.get("mailing_addresses", [])),
        "direct_deposit_enabled": body.get("direct_deposit_enabled", True),
    }
    logger.info("onboarding created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.get("/onboarding/{id}")
def detail(id: int, x_user_id: str = Header()):
    record = records.get(id)
    if record is None:
        return error(404, "onboarding not found")
    logger.info("onboarding viewed id=%s", id)
    return dict(record)


@app.patch("/onboarding/{id}")
async def update(id: int, request: Request, x_user_id: str = Header()):
    record = records.get(id)
    if record is None:
        return error(404, "onboarding not found")
    body = await object_body(request)
    if not valid_fields(body):
        return error(422, "invalid onboarding fields")
    record.update(body)
    logger.info("onboarding updated id=%s", id)
    return dict(record)


@app.post("/onboarding/{id}/setup-bookings")
async def make_booking(id: int, request: Request, x_user_id: str = Header()):
    global next_booking_id
    if id not in records:
        return error(404, "onboarding not found")
    body = await object_body(request)
    if body is None:
        return error(422, "invalid booking fields")
    lane = body.get("processing_lane")
    if isinstance(lane, str) and lane not in ("standard", "priority"):
        return error(400, "processing_lane must be one of: standard, priority")
    if (
        set(body) != {"processing_lane", "setup_tasks"}
        or not isinstance(lane, str)
        or not valid_tasks(body.get("setup_tasks"))
    ):
        return error(422, "invalid booking fields")
    if id in bookings:
        return error(400, f"booking already exists for {records[id]['tax_ssn']}")
    booking_id = next_booking_id
    next_booking_id += 1
    total = sum(PRICES[item["code"]] * item["quantity"] for item in body["setup_tasks"])
    bookings[id] = {"id": booking_id, "onboarding_id": id, "total": total}
    logger.info("setup booking created id=%s", booking_id)
    return JSONResponse(status_code=201, content=dict(bookings[id]))


@app.get("/admin/onboarding-list")
def onboarding_list():
    logger.info("onboarding list viewed")
    return {"records": [{"id": row["id"], "legal_name": row["legal_name"]} for row in records.values()]}
