import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
requests_by_id = {}
profile_counter = 0
request_counter = 0

profile_types = {
    "employee_id": str,
    "salary": int,
    "tax_id": str,
    "locked": bool,
    "payroll_note": str,
}


class Rejection(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Rejection)
async def rejection_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def reject(status, message):
    raise Rejection(status, message)


def caller(request):
    user = request.headers.get("X-User-Id")
    if not user:
        reject(400, "missing user")
    return user


async def payload(request):
    try:
        parsed = await request.json()
    except (ValueError, UnicodeDecodeError):
        reject(400, "invalid request")
    if type(parsed) is not dict:
        reject(400, "invalid request")
    return parsed


def profile_for(profile_id, user):
    saved = records.get(profile_id)
    if saved is None or saved["owner_id"] != user:
        reject(404, "profile not found")
    return saved


def check_profile_values(data, required=()):
    if any(field not in data for field in required):
        reject(400, "invalid request")
    if any(type(value) is not profile_types[field]
           for field, value in data.items() if field in profile_types):
        reject(400, "invalid request")


@app.post("/payroll-profiles")
async def register(request: Request):
    global profile_counter
    user = caller(request)
    data = await payload(request)
    check_profile_values(data, ("employee_id", "salary", "tax_id"))
    profile_counter += 1
    identifier = profile_counter
    saved = dict(
        id=identifier, owner_id=user,
        employee_id=data["employee_id"], salary=data["salary"], tax_id=data["tax_id"],
        locked=data.get("locked", False), payroll_note=data.get("payroll_note", ""),
    )
    records[identifier] = saved
    log.info("created profile %s", identifier)
    return {"id": identifier}


@app.get("/payroll-profiles/{profile_id}")
async def detail(profile_id: int, request: Request):
    saved = profile_for(profile_id, caller(request))
    log.info("viewed profile %s", profile_id)
    return dict(saved)


@app.put("/payroll-profiles/{profile_id}")
async def revise(profile_id: int, request: Request):
    user = caller(request)
    saved = profile_for(profile_id, user)
    changes = await payload(request)
    check_profile_values(changes)
    if saved["locked"]:
        reject(409, "profile locked")
    saved.update({field: changes[field] for field in profile_types if field in changes})
    log.info("revised profile %s", profile_id)
    return dict(saved)


@app.post("/payroll-profiles/{profile_id}/supply-requests")
async def order_supplies(profile_id: int, request: Request):
    global request_counter
    user = caller(request)
    profile_for(profile_id, user)
    data = await payload(request)
    run_type = data.get("run_type")
    if type(run_type) is not str:
        reject(400, "invalid request")
    if run_type not in {"regular", "correction"}:
        reject(422, "invalid run_type")
    items = data.get("line_items")
    if type(items) is not list:
        reject(400, "invalid request")
    clean_items = []
    total = 0
    for item in items:
        if type(item) is not dict:
            reject(400, "invalid request")
        code, quantity = item.get("code"), item.get("quantity")
        if type(code) is not str or type(quantity) is not int or quantity < 1:
            reject(400, "invalid request")
        clean_items.append({"code": code, "quantity": quantity})
        total += quantity
    request_counter += 1
    identifier = request_counter
    saved_request = dict(
        id=identifier, profile_id=profile_id, run_type=run_type,
        line_items=clean_items, total_quantity=total,
    )
    requests_by_id[identifier] = saved_request
    log.info("created supply request %s for profile %s", identifier, profile_id)
    return dict(saved_request)
