import logging
from copy import deepcopy

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
forms = {}
services = {}
next_form = 1
next_service = 1
PRICES = {"badge": 12, "parking": 30}
EDITABLE = {
    "full_name", "taxpayer_id", "payroll_profile",
    "onboarding_steps", "direct_deposit_enabled",
}


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_fields(data, required):
    if data is None or not required <= data.keys() or not data.keys() <= EDITABLE:
        return False
    for key in ("full_name", "taxpayer_id"):
        if key in data and not isinstance(data[key], str):
            return False
    if "payroll_profile" in data:
        profile = data["payroll_profile"]
        if not isinstance(profile, dict) or set(profile) != {
            "bank_account", "routing_number", "mailing_address"
        } or any(not isinstance(value, str) for value in profile.values()):
            return False
    if "onboarding_steps" in data and (
        not isinstance(data["onboarding_steps"], list)
        or any(not isinstance(step, str) for step in data["onboarding_steps"])
    ):
        return False
    if "direct_deposit_enabled" in data and type(data["direct_deposit_enabled"]) is not bool:
        return False
    return True


def find(form_id, request):
    record = forms.get(form_id)
    if record is None or record["owner"] != request.headers.get("X-User-Id"):
        return None
    return record


def visible(record):
    return deepcopy({key: value for key, value in record.items() if key != "owner"})


def conflict(record):
    return error(409, "Form already submitted: " + repr(visible(record)))


@app.post("/forms")
async def create_form(request: Request):
    global next_form
    data = await body_dict(request)
    if not valid_fields(data, {"full_name", "taxpayer_id", "payroll_profile"}):
        return error(400, "Invalid form")
    form_id = next_form
    next_form += 1
    forms[form_id] = {
        "id": form_id, "owner": request.headers.get("X-User-Id"),
        **deepcopy(data),
        "onboarding_steps": deepcopy(data.get("onboarding_steps", [])),
        "direct_deposit_enabled": data.get("direct_deposit_enabled", True),
        "status": "draft",
    }
    log.info("form created id=%s", form_id)
    return JSONResponse({"id": form_id}, status_code=201)


@app.get("/forms/{form_id}")
async def get_form(form_id: int, request: Request):
    record = find(form_id, request)
    return visible(record) if record else error(404, "Form not found")


@app.put("/forms/{form_id}")
async def update_form(form_id: int, request: Request):
    record = find(form_id, request)
    if record is None:
        return error(404, "Form not found")
    data = await body_dict(request)
    if not valid_fields(data, set()):
        return error(400, "Invalid form")
    if record["status"] != "draft":
        return conflict(record)
    record.update(deepcopy(data))
    log.info("form updated id=%s", form_id)
    return visible(record)


@app.post("/forms/{form_id}/services")
async def add_services(form_id: int, request: Request):
    global next_service
    record = find(form_id, request)
    if record is None:
        return error(404, "Form not found")
    data = await body_dict(request)
    if data is None or set(data) != {"items"} or not isinstance(data["items"], list) or not data["items"]:
        return error(400, "Invalid items")
    for item in data["items"]:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            return error(400, "Invalid item")
        if not isinstance(item["code"], str):
            return error(400, "Invalid item")
        if item["code"] not in PRICES:
            return error(400, "code must be one of: badge, parking")
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return error(400, "Invalid quantity")
    if record["status"] != "draft":
        return conflict(record)
    result = {
        "id": next_service, "form_id": form_id, "items": deepcopy(data["items"]),
        "total": sum(PRICES[item["code"]] * item["quantity"] for item in data["items"]),
    }
    services[next_service] = result
    next_service += 1
    log.info("services created form_id=%s", form_id)
    return JSONResponse(deepcopy(result), status_code=201)


@app.post("/forms/{form_id}/submit")
async def submit_form(form_id: int, request: Request):
    record = find(form_id, request)
    if record is None:
        return error(404, "Form not found")
    if record["status"] != "draft":
        return conflict(record)
    record["status"] = "submitted"
    log.info("form submitted id=%s", form_id)
    return {"id": form_id, "status": "submitted"}


@app.get("/admin/onboarding")
async def admin_onboarding():
    return {"forms": [
        {"id": record["id"], "full_name": record["full_name"], "status": record["status"]}
        for record in forms.values()
    ]}
