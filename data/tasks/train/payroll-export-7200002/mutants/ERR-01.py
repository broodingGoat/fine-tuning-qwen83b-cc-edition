import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
exports = {}
owners = {}
parts_requests = {}
export_ids = itertools.count(1)
part_ids = itertools.count(1)


def fail(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def caller(request):
    return request.headers.get("X-User-Id")


async def payload(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_fields(data, creating=False):
    if creating and ("employee_id" not in data or "salary" not in data):
        return False
    checks = {
        "employee_id": lambda v: isinstance(v, str) and bool(v),
        "salary": lambda v: type(v) is int and v >= 0,
        "approved": lambda v: type(v) is bool,
        "tax_id": lambda v: isinstance(v, str),
        "state": lambda v: isinstance(v, str),
    }
    return all(check(data[key]) for key, check in checks.items() if key in data)


def owned(export_id, user):
    record = exports.get(export_id)
    return record if record is not None and owners.get(export_id) == user else None


@app.post("/exports")
async def create_export(request: Request):
    user = caller(request)
    if not user:
        return fail(400, "missing header")
    data = await payload(request)
    if data is None or not valid_fields(data, creating=True):
        return fail(400, "invalid input")
    export_id = next(export_ids)
    exports[export_id] = {
        "id": export_id, "employee_id": data["employee_id"],
        "salary": data["salary"], "approved": data.get("approved", False),
        "tax_id": data.get("tax_id", ""), "state": "draft",
    }
    owners[export_id] = user
    log.info("export created id=%s", export_id)
    return JSONResponse(status_code=201, content={"id": export_id})


@app.get("/exports")
async def list_exports(request: Request):
    user = caller(request)
    if not user:
        return fail(400, "missing header")
    rows = [
        {"id": record["id"], "employee_id": record["employee_id"],
         "state": record["state"]}
        for export_id, record in exports.items() if owners.get(export_id) == user
    ]
    log.info("exports listed")
    return {"exports": rows}


@app.get("/exports/{export_id}")
async def get_export(export_id: int, request: Request):
    user = caller(request)
    if not user:
        return fail(400, "missing header")
    record = owned(export_id, user)
    if record is None:
        return fail(404, "export not found")
    log.info("export read id=%s", export_id)
    return dict(record)


@app.patch("/exports/{export_id}")
async def update_export(export_id: int, request: Request):
    user = caller(request)
    if not user:
        return fail(400, "missing header")
    record = owned(export_id, user)
    if record is None:
        return fail(404, "export not found")
    data = await payload(request)
    if data is None or not valid_fields(data):
        return fail(400, "invalid input")
    if "state" in data and data["state"] not in ("draft", "final"):
        return fail(422, f"invalid state: {data['state']}")
    record.update({key: data[key] for key in
                   ("employee_id", "salary", "approved", "tax_id", "state")
                   if key in data})
    log.info("export updated id=%s", export_id)
    return dict(record)


@app.post("/exports/{export_id}/parts-requests")
async def create_parts_request(export_id: int, request: Request):
    user = caller(request)
    if not user:
        return fail(400, "missing header")
    record = owned(export_id, user)
    if record is None:
        return fail(404, "export not found")
    data = await payload(request)
    items = data.get("items") if data is not None else None
    if (not isinstance(items, list) or not items or
        any(not isinstance(item, dict) or
            not isinstance(item.get("part_code"), str) or
            not item.get("part_code") or
            type(item.get("quantity")) is not int or
            item["quantity"] <= 0 for item in items)):
        return fail(400, "invalid input")
    if record["state"] == "final":
        return fail(409, "export is final")
    part_id = next(part_ids)
    result = {"id": part_id, "export_id": export_id,
              "total": sum(item["quantity"] for item in items)}
    parts_requests[part_id] = {**result, "items": [dict(item) for item in items]}
    log.info("parts request created id=%s", part_id)
    return JSONResponse(status_code=201, content=result)
