import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
drafts = {}
jobs = []
draft_numbers = itertools.count(1)
job_numbers = itertools.count(1)


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def handle_problem(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def require_user(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise InputProblem(400, "missing user")
    return user


def require_draft(number, user):
    draft = drafts.get(number)
    if draft is None or draft["user"] != user:
        raise InputProblem(404, "export not found")
    return draft


async def read_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputProblem(400, "invalid JSON")
    if type(value) is not dict:
        raise InputProblem(400, "invalid JSON")
    return value


def check_export(data, required):
    types = {
        "employee_id": str,
        "salary": int,
        "tax_id": str,
        "include_header": bool,
        "memo": str,
    }
    if required - data.keys() or data.keys() - types.keys():
        raise InputProblem(400, "invalid export")
    for key, value in data.items():
        if type(value) is not types[key]:
            raise InputProblem(400, "invalid export")
        if key in ("employee_id", "tax_id") and not value:
            raise InputProblem(400, "invalid export")
        if key == "salary" and value < 0:
            raise InputProblem(400, "invalid export")


def view(draft):
    names = ("id", "employee_id", "salary", "tax_id", "include_header", "memo")
    return {name: draft[name] for name in names}


@app.post("/exports")
async def register(request: Request):
    user = require_user(request)
    data = await read_object(request)
    check_export(data, {"employee_id", "salary", "tax_id"})
    number = next(draft_numbers)
    saved = {
        "id": number,
        "user": user,
        "include_header": False,
        "memo": "",
    }
    saved.update(data)
    drafts[number] = saved
    log.info("created export %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/exports/{id}")
async def inspect_export(id: int, request: Request):
    draft = require_draft(id, require_user(request))
    log.info("read export %s", id)
    return view(draft)


@app.put("/exports/{id}")
async def revise(id: int, request: Request):
    draft = require_draft(id, require_user(request))
    changes = await read_object(request)
    check_export(changes, set())
    if any(job["export_id"] == id for job in jobs):
        raise InputProblem(409, "export is locked")
    draft.update(changes)
    log.info("updated export %s", id)
    return view(draft)


@app.post("/exports/{id}/runs")
async def queue_run(id: int, request: Request):
    require_draft(id, require_user(request))
    data = await read_object(request)
    if not {"mode", "items"} <= data.keys():
        raise InputProblem(400, "invalid run")
    mode = data["mode"]
    if type(mode) is not str:
        raise InputProblem(400, "invalid run")
    if mode not in ("csv", "tsv"):
        raise InputProblem(422, "invalid mode")
    if data.keys() != {"mode", "items"} or type(data["items"]) is not list:
        raise InputProblem(400, "invalid run")
    total = 0
    for item in data["items"]:
        if (
            type(item) is not dict
            or item.keys() != {"code", "quantity"}
            or type(item["code"]) is not str
            or not item["code"]
            or type(item["quantity"]) is not int
            or item["quantity"] <= 0
        ):
            raise InputProblem(400, "invalid run")
        total += item["quantity"]
    job = {
        "id": next(job_numbers),
        "export_id": id,
        "mode": mode,
        "items": data["items"],
        "total": total,
    }
    jobs.append(job)
    log.info("created run %s for export %s", job["id"], id)
    return JSONResponse(
        {name: job[name] for name in ("id", "export_id", "mode", "total")},
        status_code=201,
    )


@app.get("/exports/{id}/summary")
async def totals(id: int, request: Request):
    draft = require_draft(id, require_user(request))
    related = [job for job in jobs if job["export_id"] == id]
    log.info("read summary for export %s", id)
    return {
        "id": id,
        "employee_id": draft["employee_id"],
        "run_count": len(related),
        "total_quantity": sum(job["total"] for job in related),
    }
