import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
exports = {}
runs = {}
next_export_id = 1
next_run_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id")


def find(export_id, user):
    record = exports.get(export_id)
    if record is None or record["owner"] != user:
        return None
    return record


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def valid_fields(body, creating=False):
    fields = {"employee_id", "salary", "tax_id", "include_header", "memo"}
    if body is None or set(body) - fields:
        return False
    if creating and not {"employee_id", "salary", "tax_id"} <= set(body):
        return False
    for field in ("employee_id", "tax_id"):
        if field in body and (not isinstance(body[field], str) or not body[field]):
            return False
    if "salary" in body and (
        type(body["salary"]) is not int or body["salary"] < 0
    ):
        return False
    if "include_header" in body and type(body["include_header"]) is not bool:
        return False
    if "memo" in body and not isinstance(body["memo"], str):
        return False
    return True


def public(record):
    return {key: record[key] for key in (
        "id", "employee_id", "salary", "tax_id", "include_header", "memo"
    )}


@app.post("/exports")
async def create_export(request: Request):
    global next_export_id
    user = caller(request)
    if not user:
        return error(400, "missing user")
    body = await object_body(request)
    if not valid_fields(body, creating=True):
        return error(400, "invalid export")
    export_id = next_export_id
    next_export_id += 1
    exports[export_id] = {
        "id": export_id,
        "owner": user,
        "employee_id": body["employee_id"],
        "salary": body["salary"],
        "tax_id": body["tax_id"],
        "include_header": body.get("include_header", False),
        "memo": body.get("memo", ""),
    }
    logger.info("export created id=%s", export_id)
    return JSONResponse(status_code=201, content={"id": export_id})


@app.get("/exports/{id}")
async def detail(id: int, request: Request):
    if not caller(request):
        return error(400, "missing user")
    record = find(id, caller(request))
    if record is None:
        return error(404, "export not found")
    logger.info("export viewed id=%s", id)
    return public(record)


@app.put("/exports/{id}")
async def update(id: int, request: Request):
    if not caller(request):
        return error(400, "missing user")
    record = find(id, caller(request))
    if record is None:
        return error(404, "export not found")
    body = await object_body(request)
    if not valid_fields(body):
        return error(400, "invalid export")
    if any(run["export_id"] == id for run in runs.values()):
        return error(409, f"export is locked for tax id {record['tax_id']}")
    record.update(body)
    logger.info("export updated id=%s", id)
    return public(record)


@app.post("/exports/{id}/runs")
async def create_run(id: int, request: Request):
    global next_run_id
    if not caller(request):
        return error(400, "missing user")
    if find(id, caller(request)) is None:
        return error(404, "export not found")
    body = await object_body(request)
    if body is None or "mode" not in body or "items" not in body:
        return error(400, "invalid run")
    if not isinstance(body["mode"], str):
        return error(400, "invalid run")
    if body["mode"] not in ("csv", "tsv"):
        return error(422, "invalid mode")
    items = body["items"]
    if (
        set(body) != {"mode", "items"}
        or not isinstance(items, list)
        or not all(
            isinstance(item, dict)
            and set(item) == {"code", "quantity"}
            and isinstance(item["code"], str)
            and bool(item["code"])
            and type(item["quantity"]) is int
            and item["quantity"] > 0
            for item in items
        )
    ):
        return error(400, "invalid run")
    total = sum(item["quantity"] for item in items)
    run_id = next_run_id
    next_run_id += 1
    run = {"id": run_id, "export_id": id, "mode": body["mode"],
           "items": items, "total": total}
    runs[run_id] = run
    logger.info("run created id=%s export_id=%s", run_id, id)
    return JSONResponse(
        status_code=201,
        content={key: run[key] for key in ("id", "export_id", "mode", "total")},
    )


@app.get("/exports/{id}/summary")
async def summary(id: int, request: Request):
    if not caller(request):
        return error(400, "missing user")
    record = find(id, caller(request))
    if record is None:
        return error(404, "export not found")
    matching = [run for run in runs.values() if run["export_id"] == id]
    logger.info("export summary viewed id=%s", id)
    return {
        "id": id,
        "employee_id": record["employee_id"],
        "run_count": len(matching),
        "total_quantity": sum(run["total"] for run in matching),
    }
