import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
intakes = {}
exports = {}
preferences = {}
next_intake = 1
next_export = 1
TYPES = {"family", "employment", "litigation"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def owner(header):
    return header if isinstance(header, str) and header else None


def row(record):
    return {key: record[key] for key in (
        "id", "name", "case_type", "case_details", "contact_email",
        "contact_phone", "status",
    )}


@app.post("/intakes")
async def create_intake(request: Request, x_user_id: str | None = Header(default=None)):
    global next_intake
    if not owner(x_user_id):
        return error(400, "invalid input")
    data = await object_body(request)
    fields = ("name", "case_type", "case_details", "contact_email", "contact_phone")
    if data is None or any(type(data.get(field)) is not str for field in fields):
        return error(400, "invalid input")
    if data["case_type"] not in TYPES:
        return error(422, "invalid case_type")
    intake_id = next_intake
    next_intake += 1
    intakes[intake_id] = {"id": intake_id, "owner": x_user_id, "status": "draft",
                          **{field: data[field] for field in fields}}
    log.info("intake created id=%s details=%s", intake_id, data)
    return {"id": intake_id}


@app.post("/intakes/{id}/submit")
async def submit_intake(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if await object_body(request) is None:
        return error(400, "invalid input")
    record = intakes.get(id)
    if not owner(x_user_id) or record is None or record["owner"] != x_user_id:
        return error(404, "not found")
    if record["status"] == "submitted":
        return error(409, "already submitted")
    record["status"] = "submitted"
    log.info("intake submitted id=%s", id)
    return {"id": id, "status": "submitted"}


@app.post("/exports")
async def create_export(request: Request, x_user_id: str | None = Header(default=None)):
    global next_export
    if not owner(x_user_id):
        return error(400, "invalid input")
    data = await object_body(request)
    ids = data.get("intake_ids") if data is not None else None
    if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
        return error(400, "invalid input")
    records = [intakes.get(i) for i in ids]
    if any(r is None or r["owner"] != x_user_id for r in records):
        return error(404, "not found")
    if any(r["status"] != "submitted" for r in records):
        return error(409, "intake not submitted")
    export_id = next_export
    next_export += 1
    result = {"export_id": export_id, "rows": [row(r) for r in records]}
    exports[export_id] = {"owner": x_user_id, "result": result}
    log.info("export created id=%s count=%s", export_id, len(ids))
    if preferences.get(x_user_id, False):
        integrations.track("intakes_exported", {"count": len(ids)})
    return result


@app.get("/exports/{id}")
async def get_export(id: int, x_user_id: str | None = Header(default=None)):
    record = exports.get(id)
    if not owner(x_user_id) or record is None or record["owner"] != x_user_id:
        return error(404, "not found")
    log.info("export viewed id=%s", id)
    return record["result"]


@app.get("/preferences/export_metrics")
async def get_preference(x_user_id: str | None = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "invalid input")
    return {"enabled": preferences.get(x_user_id, False)}


@app.put("/preferences/export_metrics")
async def set_preference(request: Request, x_user_id: str | None = Header(default=None)):
    if not owner(x_user_id):
        return error(400, "invalid input")
    data = await object_body(request)
    if data is None or type(data.get("enabled")) is not bool:
        return error(400, "invalid input")
    preferences[x_user_id] = data["enabled"]
    log.info("export metrics preference changed")
    return {"enabled": data["enabled"]}
