import logging
from itertools import count
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
add_ons = {}
record_numbers = count(1)
add_on_numbers = count(1)
FIELDS = ("name", "annual_income", "housing_type", "request_priority_review", "prior_address")
DISPLAY = ("id", "name", "housing_type", "status")
FULL = ("id",) + FIELDS + ("status",)
RATES = {"document_copy": 15, "income_verification": 20}


def error(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def json_object(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return result if isinstance(result, dict) else None


def check_fields(values, required=()):
    if values is None or any(field not in values for field in required):
        return error(400, "invalid body")
    for field, value in values.items():
        if field not in FIELDS:
            return error(400, "invalid field")
        wanted = bool if field == "request_priority_review" else int if field == "annual_income" else str
        if type(value) is not wanted:
            return error(400, "invalid field")
    if "housing_type" in values and values["housing_type"] not in {"studio", "one_bedroom"}:
        return error(422, "invalid housing_type")
    return None


def find(number, caller):
    row = records.get(number)
    return row if row is not None and row["owner"] == caller else None


def projection(row, fields):
    return {field: row[field] for field in fields}


@app.post("/applications")
async def create(request: Request, x_user_id: str = Header(...)):
    values = await json_object(request)
    problem = check_fields(values, ("name", "annual_income", "housing_type"))
    if problem is not None:
        return problem
    number = next(record_numbers)
    row = {
        "id": number,
        "owner": x_user_id,
        "request_priority_review": False,
        "prior_address": "",
        "status": "draft",
    }
    row.update(values)
    records[number] = row
    log.info("created application %s", number)
    return {"id": number}


@app.get("/applications/{id}")
async def detail(id: int, x_user_id: str = Header(...)):
    row = find(id, x_user_id)
    if row is None:
        return error(404, "not found")
    return projection(row, FULL)


@app.put("/applications/{id}")
async def update(id: int, request: Request, x_user_id: str = Header(...)):
    row = find(id, x_user_id)
    if row is None:
        return error(404, "not found")
    values = await json_object(request)
    problem = check_fields(values)
    if problem is not None:
        return problem
    if row["status"] != "draft":
        return error(400, "application already submitted")
    row.update(values)
    log.info("updated application %s", id)
    return projection(row, FULL)


@app.post("/applications/{id}/services")
async def services(id: int, request: Request, x_user_id: str = Header(...)):
    row = find(id, x_user_id)
    if row is None:
        return error(404, "not found")
    values = await json_object(request)
    if values is None or type(values.get("items")) is not list or not values["items"]:
        return error(400, "invalid items")
    amount = 0
    for line in values["items"]:
        if type(line) is not dict or type(line.get("code")) is not str or type(line.get("quantity")) is not int or line["quantity"] < 1:
            return error(400, "invalid item")
        rate = RATES.get(line["code"])
        if rate is None:
            return error(422, "invalid code")
        amount += rate * line["quantity"]
    if row["status"] != "draft":
        return error(400, "application already submitted")
    number = next(add_on_numbers)
    add_ons[number] = {"id": number, "application_id": id, "items": values["items"], "total": amount}
    log.info("created services %s", number)
    return {"id": number, "application_id": id, "total": amount}


@app.post("/applications/{id}/submit")
async def submit(id: int, request: Request, x_user_id: str = Header(...)):
    row = find(id, x_user_id)
    if row is None:
        return error(404, "not found")
    values = await json_object(request)
    if values is None or values:
        return error(400, "invalid body")
    if row["status"] != "draft":
        return error(400, "application already submitted")
    row["status"] = "submitted"
    log.info("submitted application %s", id)
    return {"id": id, "status": "submitted"}


@app.get("/admin/applications/queue")
async def queue():
    return {"applications": [projection(row, DISPLAY) for row in records.values()]}
