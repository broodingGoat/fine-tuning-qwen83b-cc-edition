import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
store = {}
slots = {}
sequence = {"employee": 0, "booking": 0}
RATES = {"identity_check": 15, "payroll_entry": 25}
TEXT = ("legal_name", "tax_ssn", "payroll_account")
OPTIONAL = ("mailing_addresses", "direct_deposit_enabled")


def fail(code, reason):
    return JSONResponse({"detail": reason}, status_code=code)


async def read_json(request):
    try:
        value = await request.json()
        return value if type(value) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def check_employee(payload, creation):
    if payload is None or set(payload).difference(TEXT + OPTIONAL):
        return False
    if creation and any(field not in payload for field in TEXT):
        return False
    for field in TEXT:
        if field in payload and (type(payload[field]) is not str or not payload[field].strip()):
            return False
    if "mailing_addresses" in payload:
        addresses = payload["mailing_addresses"]
        if type(addresses) is not list or any(type(address) is not str for address in addresses):
            return False
    if "direct_deposit_enabled" in payload and type(payload["direct_deposit_enabled"]) is not bool:
        return False
    return True


def check_booking(payload):
    if set(payload) != {"processing_lane", "setup_tasks"}:
        return False
    tasks = payload["setup_tasks"]
    if type(tasks) is not list or not tasks:
        return False
    for task in tasks:
        if type(task) is not dict or set(task) != {"code", "quantity"}:
            return False
        if type(task["code"]) is not str or task["code"] not in RATES:
            return False
        if type(task["quantity"]) is not int or task["quantity"] <= 0:
            return False
    return True


@app.post("/onboarding")
async def add_employee(request: Request, x_user_id: str = Header()):
    payload = await read_json(request)
    if not check_employee(payload, True):
        return fail(422, "invalid onboarding fields")
    sequence["employee"] += 1
    key = sequence["employee"]
    row = {
        "id": key,
        "employee_user_id": x_user_id,
        "mailing_addresses": [],
        "direct_deposit_enabled": True,
    }
    row.update(payload)
    store[key] = row
    log.info("created onboarding id=%s", key)
    return JSONResponse({"id": key}, status_code=201)


@app.get("/onboarding/{id}")
def get_employee(id: int, x_user_id: str = Header()):
    if id not in store:
        return fail(404, "onboarding not found")
    log.info("read onboarding id=%s", id)
    return dict(store[id])


@app.patch("/onboarding/{id}")
async def change_employee(id: int, request: Request, x_user_id: str = Header()):
    if id not in store:
        return fail(404, "onboarding not found")
    payload = await read_json(request)
    if not check_employee(payload, False):
        return fail(422, "invalid onboarding fields")
    store[id].update(payload)
    log.info("changed onboarding id=%s", id)
    return dict(store[id])


@app.post("/onboarding/{id}/setup-bookings")
async def add_booking(id: int, request: Request, x_user_id: str = Header()):
    if id not in store:
        return fail(404, "onboarding not found")
    payload = await read_json(request)
    if payload is None:
        return fail(422, "invalid booking fields")
    lane = payload.get("processing_lane")
    if type(lane) is str and lane not in ("standard", "priority"):
        return fail(400, "processing_lane must be one of: standard, priority")
    if type(lane) is not str or not check_booking(payload):
        return fail(422, "invalid booking fields")
    if id in slots:
        return fail(400, "booking already exists")
    sequence["booking"] += 1
    booking_id = sequence["booking"]
    total = sum(RATES[task["code"]] * task["quantity"] for task in payload["setup_tasks"])
    slots[id] = (booking_id, total)
    log.info("created setup booking id=%s", booking_id)
    return JSONResponse(
        {"id": booking_id, "onboarding_id": id, "total": total},
        status_code=201,
    )


@app.get("/admin/onboarding-list")
def list_employees():
    log.info("listed onboarding records")
    return {
        "records": [
            {"id": key, "legal_name": row["legal_name"]}
            for key, row in store.items()
        ]
    }
