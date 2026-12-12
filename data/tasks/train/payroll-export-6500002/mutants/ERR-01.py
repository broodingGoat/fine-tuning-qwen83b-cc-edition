import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
supply_requests = {}
next_profile_id = 1
next_request_id = 1

FIELDS = {
    "employee_id": str,
    "salary": int,
    "tax_id": str,
    "locked": bool,
    "payroll_note": str,
}


def fail(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_fields(data, required=()):
    if data is None or any(key not in data for key in required):
        return False
    for key, kind in FIELDS.items():
        if key in data and type(data[key]) is not kind:
            return False
    return True


def owned(profile_id, owner):
    record = profiles.get(profile_id)
    return record if record is not None and record["owner_id"] == owner else None


@app.post("/payroll-profiles")
async def create_profile(request: Request):
    global next_profile_id
    owner = request.headers.get("X-User-Id")
    data = await body_dict(request)
    if not owner or not valid_fields(data, ("employee_id", "salary", "tax_id")):
        return fail(400, "invalid request")
    identifier = next_profile_id
    next_profile_id += 1
    profiles[identifier] = {
        "id": identifier,
        "owner_id": owner,
        "employee_id": data["employee_id"],
        "salary": data["salary"],
        "tax_id": data["tax_id"],
        "locked": data.get("locked", False),
        "payroll_note": data.get("payroll_note", ""),
    }
    logger.info("profile created id=%s", identifier)
    return {"id": identifier}


@app.get("/payroll-profiles/{profile_id}")
async def get_profile(profile_id: int, request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return fail(400, "missing user")
    record = owned(profile_id, owner)
    if record is None:
        return fail(404, "profile not found")
    logger.info("profile read id=%s", profile_id)
    return record.copy()


@app.put("/payroll-profiles/{profile_id}")
async def update_profile(profile_id: int, request: Request):
    owner = request.headers.get("X-User-Id")
    if not owner:
        return fail(400, "missing user")
    record = owned(profile_id, owner)
    if record is None:
        return fail(404, "profile not found")
    data = await body_dict(request)
    if not valid_fields(data):
        return fail(400, "invalid request")
    if record["locked"]:
        return fail(409, f"profile locked: tax id {record['tax_id']}")
    record.update({key: value for key, value in data.items() if key in FIELDS})
    logger.info("profile updated id=%s", profile_id)
    return record.copy()


@app.post("/payroll-profiles/{profile_id}/supply-requests")
async def create_supply_request(profile_id: int, request: Request):
    global next_request_id
    owner = request.headers.get("X-User-Id")
    if not owner:
        return fail(400, "missing user")
    if owned(profile_id, owner) is None:
        return fail(404, "profile not found")
    data = await body_dict(request)
    if data is None or type(data.get("run_type")) is not str:
        return fail(400, "invalid request")
    if data["run_type"] not in ("regular", "correction"):
        return fail(422, "invalid run_type")
    items = data.get("line_items")
    if not isinstance(items, list) or any(
        not isinstance(item, dict)
        or type(item.get("code")) is not str
        or type(item.get("quantity")) is not int
        or item["quantity"] <= 0
        for item in items
    ):
        return fail(400, "invalid request")
    identifier = next_request_id
    next_request_id += 1
    result = {
        "id": identifier,
        "profile_id": profile_id,
        "run_type": data["run_type"],
        "line_items": [{"code": item["code"], "quantity": item["quantity"]} for item in items],
        "total_quantity": sum(item["quantity"] for item in items),
    }
    supply_requests[identifier] = result
    logger.info("supply request created id=%s profile_id=%s", identifier, profile_id)
    return result.copy()
