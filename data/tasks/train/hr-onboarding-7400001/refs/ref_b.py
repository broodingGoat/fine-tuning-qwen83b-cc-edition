import logging
from copy import deepcopy

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
_records = {}
_addons = []
_serial = 0
_allowed = ("badge", "parking")
_rates = (12, 30)
_editable = frozenset((
    "full_name", "taxpayer_id", "payroll_profile",
    "onboarding_steps", "direct_deposit_enabled",
))


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def handle_problem(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


async def object_body(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputProblem(400, "Invalid JSON")
    if type(result) is not dict:
        raise InputProblem(400, "Expected an object")
    return result


def validate_form(data, creating=False):
    if not set(data).issubset(_editable):
        raise InputProblem(400, "Invalid form fields")
    if creating and not {"full_name", "taxpayer_id", "payroll_profile"}.issubset(data):
        raise InputProblem(400, "Missing form fields")
    for field in ("full_name", "taxpayer_id"):
        if field in data and type(data[field]) is not str:
            raise InputProblem(400, "Invalid form field")
    if "payroll_profile" in data:
        profile = data["payroll_profile"]
        if type(profile) is not dict or set(profile) != {
            "bank_account", "routing_number", "mailing_address"
        }:
            raise InputProblem(400, "Invalid payroll profile")
        if any(type(value) is not str for value in profile.values()):
            raise InputProblem(400, "Invalid payroll profile")
    if "onboarding_steps" in data:
        steps = data["onboarding_steps"]
        if type(steps) is not list or any(type(step) is not str for step in steps):
            raise InputProblem(400, "Invalid onboarding steps")
    if "direct_deposit_enabled" in data and type(data["direct_deposit_enabled"]) is not bool:
        raise InputProblem(400, "Invalid direct deposit setting")


def owned(form_id, request):
    record = _records.get(form_id)
    if record is None or record["_user"] != request.headers.get("X-User-Id"):
        raise InputProblem(404, "Form not found")
    return record


def public(record):
    result = deepcopy(record)
    result.pop("_user")
    return result


def draft(record):
    if record["status"] != "draft":
        raise InputProblem(409, "Form already submitted")


@app.post("/forms")
async def register(request: Request):
    global _serial
    data = await object_body(request)
    validate_form(data, creating=True)
    _serial += 1
    record = {
        "id": _serial,
        "full_name": data["full_name"],
        "taxpayer_id": data["taxpayer_id"],
        "payroll_profile": deepcopy(data["payroll_profile"]),
        "onboarding_steps": deepcopy(data.get("onboarding_steps", [])),
        "direct_deposit_enabled": data.get("direct_deposit_enabled", True),
        "status": "draft",
        "_user": request.headers.get("X-User-Id"),
    }
    _records[_serial] = record
    logger.info("created form %s", _serial)
    return JSONResponse({"id": _serial}, status_code=201)


@app.get("/forms/{form_id}")
async def detail(form_id: int, request: Request):
    return public(owned(form_id, request))


@app.put("/forms/{form_id}")
async def revise(form_id: int, request: Request):
    record = owned(form_id, request)
    changes = await object_body(request)
    validate_form(changes)
    draft(record)
    record.update(deepcopy(changes))
    logger.info("updated form %s", form_id)
    return public(record)


@app.post("/forms/{form_id}/services")
async def services(form_id: int, request: Request):
    record = owned(form_id, request)
    data = await object_body(request)
    if set(data) != {"items"} or type(data["items"]) is not list or not data["items"]:
        raise InputProblem(400, "Invalid items")
    total = 0
    for item in data["items"]:
        if type(item) is not dict or set(item) != {"code", "quantity"}:
            raise InputProblem(400, "Invalid item")
        code, quantity = item["code"], item["quantity"]
        if type(code) is not str:
            raise InputProblem(400, "Invalid code")
        if code not in _allowed:
            raise InputProblem(400, "code must be one of: badge, parking")
        if type(quantity) is not int or quantity < 1:
            raise InputProblem(400, "Invalid quantity")
        total += _rates[_allowed.index(code)] * quantity
    draft(record)
    result = {
        "id": len(_addons) + 1,
        "form_id": form_id,
        "items": deepcopy(data["items"]),
        "total": total,
    }
    _addons.append(result)
    logger.info("created services for form %s", form_id)
    return JSONResponse(deepcopy(result), status_code=201)


@app.post("/forms/{form_id}/submit")
async def submit(form_id: int, request: Request):
    record = owned(form_id, request)
    draft(record)
    record["status"] = "submitted"
    logger.info("submitted form %s", form_id)
    return {"id": form_id, "status": "submitted"}


@app.get("/admin/onboarding")
async def queue():
    rows = []
    for record in _records.values():
        rows.append({
            "id": record["id"],
            "full_name": record["full_name"],
            "status": record["status"],
        })
    return {"forms": rows}
