import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
addon_sets = {}
prices = {"payslip": 4, "tax_summary": 7}
editable = {
    "employee_id": str,
    "salary": int,
    "tax_id": str,
    "include_bonus": bool,
    "export_note": str,
    "state": str,
}


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def input_problem_handler(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def fail(status, message):
    raise InputProblem(status, message)


async def parse(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(422, "invalid input")
    if type(result) is not dict:
        fail(422, "invalid input")
    return result


def actor(request):
    value = request.headers.get("X-User-Id")
    if not value:
        fail(422, "invalid input")
    return value


def checked_record(request, record_id):
    person = actor(request)
    record = records.get(record_id)
    if record is None or record["_owner"] != person:
        fail(404, "not found")
    return record


def exposed(record):
    return dict((key, record[key]) for key in (
        "id", "employee_id", "salary", "tax_id",
        "include_bonus", "export_note", "state",
    ))


def check_fields(data, allowed, required=()):
    if not set(required).issubset(data) or not set(data).issubset(allowed):
        fail(422, "invalid input")
    for field, value in data.items():
        if type(value) is not allowed[field]:
            fail(422, "invalid input")
    if "state" in data and data["state"] not in ("draft", "finalized"):
        fail(422, "invalid state")


@app.post("/exports", status_code=201)
async def register(request: Request):
    person = actor(request)
    data = await parse(request)
    allowed = {key: kind for key, kind in editable.items() if key != "state"}
    check_fields(data, allowed, ("employee_id", "salary", "tax_id"))
    number = len(records) + 1
    record = {
        **data,
        "id": number,
        "include_bonus": data.get("include_bonus", False),
        "export_note": data.get("export_note", ""),
        "state": "draft",
        "_owner": person,
    }
    records[number] = record
    log.info("created export %s", number)
    return {"id": number}


@app.get("/exports/{record_id}")
async def show(record_id: int, request: Request):
    record = checked_record(request, record_id)
    log.info("viewed export %s", record_id)
    return exposed(record)


@app.patch("/exports/{record_id}")
async def revise(record_id: int, request: Request):
    record = checked_record(request, record_id)
    if record["state"] == "finalized":
        fail(400, "export finalized")
    changes = await parse(request)
    check_fields(changes, editable)
    record.update(changes)
    log.info("updated export %s", record_id)
    return exposed(record)


@app.post("/exports/{record_id}/addons", status_code=201)
async def add_services(record_id: int, request: Request):
    record = checked_record(request, record_id)
    if record["state"] == "finalized":
        fail(400, "export finalized")
    data = await parse(request)
    if set(data) != {"items"} or type(data["items"]) is not list or not data["items"]:
        fail(422, "invalid input")
    for line in data["items"]:
        if type(line) is not dict or set(line) != {"code", "quantity"}:
            fail(422, "invalid input")
        if type(line["code"]) is not str:
            fail(422, "invalid input")
        if line["code"] not in prices:
            fail(422, "invalid code")
        if type(line["quantity"]) is not int or line["quantity"] < 1:
            fail(422, "invalid input")
    number = len(addon_sets) + 1
    result = {
        "id": number,
        "export_id": record_id,
        "items": data["items"],
        "total": sum(prices[line["code"]] * line["quantity"] for line in data["items"]),
    }
    addon_sets[number] = result
    log.info("created addons %s for export %s", number, record_id)
    return JSONResponse(result, status_code=201)
