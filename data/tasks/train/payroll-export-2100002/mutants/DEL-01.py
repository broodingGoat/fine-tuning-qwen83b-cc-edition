import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
FIELDS = ("employee_id", "salary", "tax_id", "created_day", "export_kind")


def error(status, text):
    return JSONResponse(status_code=status, content={"error": text})


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def integer(value):
    return type(value) is int


def owned(record_id, user):
    row = records.get(record_id)
    if row is None or row["owner_id"] != user or row["deleted"]:
        return None
    return row


def public(row):
    return {key: row[key] for key in ("id", *FIELDS, "status")}


@app.post("/exports")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    body = await object_body(request)
    if (
        x_user_id is None
        or body is None
        or any(field not in body for field in FIELDS)
        or not isinstance(body["employee_id"], str)
        or not isinstance(body["tax_id"], str)
        or not integer(body["salary"])
        or not integer(body["created_day"])
        or not isinstance(body["export_kind"], str)
    ):
        return error(422, "invalid input")
    if body["export_kind"] not in ("payroll", "tax"):
        return error(422, "invalid export_kind")
    record_id = next_id
    next_id += 1
    records[record_id] = {
        "id": record_id,
        "owner_id": x_user_id,
        **{field: body[field] for field in FIELDS},
        "status": "queued",
        "deleted": False,
    }
    log.info("export queued id=%s", record_id)
    return {"id": record_id}


@app.get("/exports/{id}")
def get_export(id: int, x_user_id: str | None = Header(default=None)):
    row = owned(id, x_user_id)
    return public(row) if row is not None else error(404, "not found")


@app.post("/exports/{id}/complete")
async def complete(id: int, request: Request, x_user_id: str | None = Header(default=None)):
    body = await object_body(request)
    if body is None or body:
        return error(422, "invalid input")
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "not found")
    if row["status"] != "queued":
        return error(400, "export is already ready")
    row["status"] = "ready"
    log.info("export ready id=%s", id)
    return {"id": id, "status": "ready"}


@app.delete("/exports/{id}")
def delete_export(id: int, x_user_id: str | None = Header(default=None)):
    row = owned(id, x_user_id)
    if row is None:
        return error(404, "not found")
    row["deleted"] = True
    log.info("export deleted id=%s", id)
    return {"id": id, "status": "deleted"}


@app.post("/admin/retention/run")
async def retention(request: Request):
    body = await object_body(request)
    if body is None or not integer(body.get("through_day")):
        return error(422, "invalid input")
    removed = sorted(
        id for id, row in records.items()
        if not row["deleted"] and row["status"] == "ready"
        and row["created_day"] <= body["through_day"]
    )
    for id in removed:
        records[id]["deleted"] = True
    log.info("retention run removed=%s", len(removed))
    return {"deleted_ids": removed}


@app.get("/admin/exports")
def all_exports():
    return {
        "exports": [
            {key: value for key, value in records[id].items() if key != "deleted"}
            for id in sorted(records)
        ]
    }
