import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
exports = {}
addons = {}
next_export = 1
next_addon = 1
PRICES = {"payslip": 4, "tax_summary": 7}
FIELD_TYPES = {
    "employee_id": str,
    "salary": int,
    "tax_id": str,
    "include_bonus": bool,
    "export_note": str,
    "state": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def valid_type(value, kind):
    return type(value) is kind


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(request, export_id):
    record = exports.get(export_id)
    if record is None or record.get("_owner") != owner(request):
        return None
    return record


def public(record):
    return {key: value for key, value in record.items() if key != "_owner"}


@app.post("/exports")
async def create_export(request: Request):
    global next_export
    who = owner(request)
    if who is None:
        return error(422, "invalid input")
    data = await body_object(request)
    if data is None or any(
        key not in data for key in ("employee_id", "salary", "tax_id")
    ):
        return error(422, "invalid input")
    if any(
        key in data and not valid_type(data[key], kind)
        for key, kind in FIELD_TYPES.items()
        if key != "state"
    ) or "state" in data:
        return error(422, "invalid input")
    if set(data) - (set(FIELD_TYPES) - {"state"}):
        return error(422, "invalid input")
    export_id = next_export
    next_export += 1
    record = {
        "id": export_id,
        "employee_id": data["employee_id"],
        "salary": data["salary"],
        "tax_id": data["tax_id"],
        "include_bonus": data.get("include_bonus", False),
        "export_note": data.get("export_note", ""),
        "state": "draft",
        "_owner": who,
    }
    exports[export_id] = record
    logger.info("export created id=%s", export_id)
    return JSONResponse(status_code=201, content={"id": export_id})


@app.get("/exports/{export_id}")
async def detail(export_id: int, request: Request):
    if owner(request) is None:
        return error(422, "invalid input")
    record = find(request, export_id)
    if record is None:
        return error(404, "not found")
    logger.info("export viewed id=%s", export_id)
    return public(record)


@app.patch("/exports/{export_id}")
async def update(export_id: int, request: Request):
    if owner(request) is None:
        return error(422, "invalid input")
    record = find(request, export_id)
    if record is None:
        return error(404, "not found")
    if record["state"] == "finalized":
        return error(400, "export finalized")
    data = await body_object(request)
    if data is None or set(data) - set(FIELD_TYPES):
        return error(422, "invalid input")
    if any(
        not valid_type(value, FIELD_TYPES[key]) for key, value in data.items()
    ):
        return error(422, "invalid input")
    if "state" in data and data["state"] not in ("draft", "finalized"):
        return error(422, "invalid state")
    record.update(data)
    logger.info("export updated id=%s", export_id)
    return public(record)


@app.post("/exports/{export_id}/addons")
async def create_addons(export_id: int, request: Request):
    global next_addon
    if owner(request) is None:
        return error(422, "invalid input")
    record = find(request, export_id)
    if record is None:
        return error(404, "not found")
    if record["state"] == "finalized":
        return error(400, "export finalized")
    data = await body_object(request)
    if data is None or set(data) != {"items"}:
        return error(422, "invalid input")
    items = data["items"]
    if not isinstance(items, list) or not items:
        return error(422, "invalid input")
    for item in items:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            return error(422, "invalid input")
        if not isinstance(item["code"], str):
            return error(422, "invalid input")
        if item["code"] not in PRICES:
            return error(422, "invalid code")
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return error(422, "invalid input")
    addon_id = next_addon
    next_addon += 1
    result = {
        "id": addon_id,
        "export_id": export_id,
        "items": items,
        "total": sum(PRICES[item["code"]] * item["quantity"] for item in items),
    }
    addons[addon_id] = result
    logger.info("addons created id=%s export=%s", addon_id, export_id)
    return JSONResponse(status_code=201, content=result)
