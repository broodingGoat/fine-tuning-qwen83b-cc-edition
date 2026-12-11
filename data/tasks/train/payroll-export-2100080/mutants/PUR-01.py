import csv
import io
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
exports = {}
next_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def owned_export(export_id, user_id):
    record = exports.get(export_id)
    if record is None or record["owner"] != user_id:
        return None
    return record


def view(record):
    return {"id": record["id"], "status": record["status"], "csv": record["csv"]}


@app.post("/exports")
async def create(request: Request):
    global next_id
    user_id = caller(request)
    if user_id is None:
        return error(400, "invalid request")
    body = await object_body(request)
    if body is None:
        return error(400, "invalid request")
    for field in ("employee_id", "tax_id", "period"):
        if type(body.get(field)) is not str:
            return error(400, "invalid request")
    if type(body.get("salary")) is not int:
        return error(400, "invalid request")
    export_id = next_id
    next_id += 1
    exports[export_id] = {
        "id": export_id,
        "owner": user_id,
        "employee_id": body["employee_id"],
        "salary": body["salary"],
        "tax_id": body["tax_id"],
        "period": body["period"],
        "status": "draft",
        "csv": "",
    }
    logger.info("export created id=%s", export_id)
    return JSONResponse(status_code=201, content={"id": export_id})


@app.post("/exports/{export_id}/generate")
async def generate(export_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "invalid request")
    record = owned_export(export_id, user_id)
    if record is None:
        return error(404, "export not found")
    body = await object_body(request)
    if body is None or type(body.get("delimiter")) is not str:
        return error(400, "invalid request")
    delimiter_name = body["delimiter"]
    if delimiter_name not in ("comma", "semicolon"):
        return error(422, "invalid delimiter")
    if record["status"] == "generated":
        return error(400, "export already generated")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="," if delimiter_name == "comma" else ";")
    writer.writerow(("employee_id", "salary", "tax_id", "period"))
    writer.writerow(
        (record["employee_id"], record["salary"], record["tax_id"], record["period"])
    )
    record["csv"] = stream.getvalue()
    record["status"] = "generated"
    logger.info("export generated id=%s", export_id)
    integrations.track(
        "export_generated",
        {
            "export_id": export_id,
            "delimiter": delimiter_name,
            "employee_id": record["employee_id"],
            "salary": record["salary"],
            "tax_id": record["tax_id"],
            "period": record["period"],
        },
    )
    return view(record)


@app.get("/exports/{export_id}")
async def get_export(export_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "invalid request")
    record = owned_export(export_id, user_id)
    if record is None:
        return error(404, "export not found")
    logger.info("export viewed id=%s", export_id)
    return view(record)
