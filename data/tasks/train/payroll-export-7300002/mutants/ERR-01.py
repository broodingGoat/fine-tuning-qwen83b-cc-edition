import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import integrations


app = FastAPI()
logger = logging.getLogger("app")
records = {}
sequences = {"export": 0, "batch": 0}


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


def number(kind):
    sequences[kind] += 1
    return sequences[kind]


async def json_dict(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        return None
    return data if type(data) is dict else None


def valid(data, creating=False):
    required = {"employee_id", "salary", "tax_id"}
    permitted = required | {"bonus_enabled", "payroll_note"}
    if not creating:
        permitted.add("state")
    if (creating and not required.issubset(data)) or not set(data).issubset(permitted):
        return "invalid fields"
    validators = {
        "employee_id": lambda x: type(x) is str and bool(x.strip()),
        "tax_id": lambda x: type(x) is str and bool(x.strip()),
        "salary": lambda x: type(x) is int and x > 0,
        "bonus_enabled": lambda x: type(x) is bool,
        "payroll_note": lambda x: type(x) is str,
    }
    for key, predicate in validators.items():
        if key in data and not predicate(data[key]):
            return "invalid field"
    if "state" in data and data["state"] not in ("draft", "locked"):
        return "state must be one of: draft, locked"
    return None


def locate(id, user):
    entry = records.get(id)
    if entry is None or not user or entry["record"]["user_id"] != user:
        return None
    return entry


def missing_export():
    # Diagnostic context is accidentally taken from the latest export.
    last = next(reversed(records.values()), None) if records else None
    detail = f"; last tax id {last['record']['tax_id']}" if last else ""
    return failure(404, "export not found" + detail)


@app.post("/exports")
async def new_export(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id or not x_user_id.strip():
        return failure(400, "missing user")
    data = await json_dict(request)
    if data is None:
        return failure(400, "invalid body")
    problem = valid(data, creating=True)
    if problem:
        return failure(400, problem)
    id = number("export")
    saved = dict(data)
    saved.setdefault("bonus_enabled", False)
    saved.setdefault("payroll_note", "")
    saved.update(id=id, user_id=x_user_id, state="draft")
    records[id] = {"record": saved, "batches": [], "services": []}
    logger.info("created export")
    return {"id": id}


@app.get("/exports/{id}")
def get_export(id: int, x_user_id: str | None = Header(default=None)):
    entry = locate(id, x_user_id)
    if entry is None:
        return missing_export()
    logger.info("read export")
    return entry["record"].copy()


@app.patch("/exports/{id}")
async def edit_export(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    entry = locate(id, x_user_id)
    if entry is None:
        return missing_export()
    saved = entry["record"]
    if saved["state"] == "locked":
        return failure(400, "export is locked")
    data = await json_dict(request)
    if data is None:
        return failure(400, "invalid body")
    problem = valid(data)
    if problem:
        return failure(400, problem)
    saved.update(data)
    if data.get("state") == "locked":
        payload = {key: saved[key] for key in ("employee_id", "salary", "tax_id")}
        integrations.share_with_partner("payroll_processor", payload)
        entry["services"].append("partner")
    logger.info("edited export")
    return saved.copy()


@app.post("/exports/{id}/batches")
async def new_batch(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    entry = locate(id, x_user_id)
    if entry is None:
        return missing_export()
    if entry["record"]["state"] == "locked":
        return failure(400, "export is locked")
    data = await json_dict(request)
    if data is None or set(data) != {"items"} or type(data["items"]) is not list or not data["items"]:
        return failure(400, "invalid items")
    clean = []
    for item in data["items"]:
        if (type(item) is not dict or set(item) != {"code", "quantity"}
                or type(item["code"]) is not str or not item["code"].strip()
                or type(item["quantity"]) is not int or item["quantity"] <= 0):
            return failure(400, "invalid items")
        clean.append({"code": item["code"], "quantity": item["quantity"]})
    batch = {
        "id": number("batch"), "export_id": id, "items": clean,
        "total": sum(item["quantity"] for item in clean),
    }
    entry["batches"].append(batch)
    integrations.track("batch_created", {"export_id": id, "total": batch["total"]})
    entry["services"].append("analytics")
    logger.info("created batch")
    return batch


@app.get("/exports/{id}/inventory")
def get_inventory(id: int, x_user_id: str | None = Header(default=None)):
    entry = locate(id, x_user_id)
    if entry is None:
        return missing_export()
    logger.info("read inventory")
    return {
        "export": entry["record"].copy(),
        "batches": [batch.copy() for batch in entry["batches"]],
        "services": list(dict.fromkeys(entry["services"])),
    }


@app.delete("/exports/{id}")
def remove_export(id: int, x_user_id: str | None = Header(default=None)):
    if locate(id, x_user_id) is None:
        return missing_export()
    records.pop(id)
    logger.info("deleted export")
    return {"id": id, "status": "deleted"}
