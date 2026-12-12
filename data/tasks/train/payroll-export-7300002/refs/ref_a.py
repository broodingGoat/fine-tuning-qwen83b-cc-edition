import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations


app = FastAPI()
log = logging.getLogger("app")
exports = {}
batches = {}
service_history = {}
next_export = 1
next_batch = 1
FIELDS = {"employee_id", "salary", "tax_id", "bonus_enabled", "payroll_note", "state"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def find(record_id, user):
    record = exports.get(record_id)
    return record if record is not None and user and record["user_id"] == user else None


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def check_fields(data, creation=False):
    if creation and not {"employee_id", "salary", "tax_id"} <= data.keys():
        return "missing required field"
    allowed = FIELDS - {"state"} if creation else FIELDS
    if not set(data) <= allowed:
        return "unknown field"
    for field in ("employee_id", "tax_id"):
        if field in data and (type(data[field]) is not str or not data[field].strip()):
            return "invalid field"
    if "salary" in data and (type(data["salary"]) is not int or data["salary"] <= 0):
        return "invalid field"
    if "bonus_enabled" in data and type(data["bonus_enabled"]) is not bool:
        return "invalid field"
    if "payroll_note" in data and type(data["payroll_note"]) is not str:
        return "invalid field"
    if "state" in data and data["state"] not in ("draft", "locked"):
        return "state must be one of: draft, locked"
    return None


@app.post("/exports")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_export
    if not x_user_id or not x_user_id.strip():
        return error(400, "missing user")
    data = await body_object(request)
    if data is None:
        return error(400, "invalid body")
    issue = check_fields(data, True)
    if issue:
        return error(400, issue)
    record_id = next_export
    next_export += 1
    exports[record_id] = {
        "id": record_id, "user_id": x_user_id,
        "employee_id": data["employee_id"], "salary": data["salary"],
        "tax_id": data["tax_id"],
        "bonus_enabled": data.get("bonus_enabled", False),
        "payroll_note": data.get("payroll_note", ""), "state": "draft",
    }
    batches[record_id] = []
    service_history[record_id] = []
    log.info("export created")
    return {"id": record_id}


@app.get("/exports/{id}")
def detail(id: int, x_user_id: str | None = Header(default=None)):
    record = find(id, x_user_id)
    if record is None:
        return error(404, "export not found")
    log.info("export viewed")
    return dict(record)


@app.patch("/exports/{id}")
async def change(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    record = find(id, x_user_id)
    if record is None:
        return error(404, "export not found")
    if record["state"] == "locked":
        return error(400, "export is locked")
    data = await body_object(request)
    if data is None:
        return error(400, "invalid body")
    issue = check_fields(data)
    if issue:
        return error(400, issue)
    record.update(data)
    if data.get("state") == "locked":
        integrations.share_with_partner(
            "payroll_processor",
            {"employee_id": record["employee_id"], "salary": record["salary"],
             "tax_id": record["tax_id"]},
        )
        service_history[id].append("partner")
    log.info("export updated")
    return dict(record)


@app.post("/exports/{id}/batches")
async def add_batch(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    global next_batch
    record = find(id, x_user_id)
    if record is None:
        return error(404, "export not found")
    if record["state"] == "locked":
        return error(400, "export is locked")
    data = await body_object(request)
    if data is None or set(data) != {"items"} or type(data["items"]) is not list or not data["items"]:
        return error(400, "invalid items")
    items = data["items"]
    for item in items:
        if (type(item) is not dict or set(item) != {"code", "quantity"}
                or type(item["code"]) is not str or not item["code"].strip()
                or type(item["quantity"]) is not int or item["quantity"] <= 0):
            return error(400, "invalid items")
    result = {
        "id": next_batch, "export_id": id,
        "items": [{"code": item["code"], "quantity": item["quantity"]} for item in items],
        "total": sum(item["quantity"] for item in items),
    }
    next_batch += 1
    batches[id].append(result)
    integrations.track("batch_created", {"export_id": id, "total": result["total"]})
    service_history[id].append("analytics")
    log.info("batch created")
    return result


@app.get("/exports/{id}/inventory")
def inventory(id: int, x_user_id: str | None = Header(default=None)):
    record = find(id, x_user_id)
    if record is None:
        return error(404, "export not found")
    log.info("inventory viewed")
    return {
        "export": dict(record),
        "batches": list(batches[id]),
        "services": list(dict.fromkeys(service_history[id])),
    }


@app.delete("/exports/{id}")
def delete(id: int, x_user_id: str | None = Header(default=None)):
    if find(id, x_user_id) is None:
        return error(404, "export not found")
    del exports[id]
    del batches[id]
    del service_history[id]
    log.info("export deleted")
    return {"id": id, "status": "deleted"}
