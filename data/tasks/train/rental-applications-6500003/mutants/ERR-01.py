import logging
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
applications = {}
services = {}
next_application_id = 1
next_service_id = 1
TYPES = {
    "name": str,
    "annual_income": int,
    "housing_type": str,
    "request_priority_review": bool,
    "prior_address": str,
}
PRICES = {"document_copy": 15, "income_verification": 20}


class InputProblem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputProblem)
async def input_problem_handler(request, exc):
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputProblem(400, "invalid JSON")
    if not isinstance(value, dict):
        raise InputProblem(400, "invalid body")
    return value


def validate_application(data, creating=False):
    if creating and any(key not in data for key in ("name", "annual_income", "housing_type")):
        raise InputProblem(400, "missing field")
    if any(key not in TYPES or type(value) is not TYPES[key] for key, value in data.items()):
        raise InputProblem(400, "invalid field")
    if "housing_type" in data and data["housing_type"] not in ("studio", "one_bedroom"):
        raise InputProblem(422, "invalid housing_type")


def owned(record_id, user_id):
    record = applications.get(record_id)
    if record is None or record["owner"] != user_id:
        raise InputProblem(404, "not found")
    return record


def public(record):
    return {key: record[key] for key in (
        "id", "name", "annual_income", "housing_type",
        "request_priority_review", "prior_address", "status"
    )}


@app.post("/applications")
async def create(request: Request, x_user_id: str = Header(...)):
    global next_application_id
    data = await body_dict(request)
    validate_application(data, creating=True)
    record_id = next_application_id
    next_application_id += 1
    applications[record_id] = {
        "id": record_id, "owner": x_user_id, "name": data["name"],
        "annual_income": data["annual_income"], "housing_type": data["housing_type"],
        "request_priority_review": data.get("request_priority_review", False),
        "prior_address": data.get("prior_address", ""), "status": "draft",
    }
    logger.info("application created id=%s", record_id)
    return {"id": record_id}


@app.get("/applications/{id}")
async def detail(id: int, x_user_id: str = Header(...)):
    return public(owned(id, x_user_id))


@app.put("/applications/{id}")
async def update(id: int, request: Request, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    data = await body_dict(request)
    validate_application(data)
    if record["status"] == "submitted":
        raise InputProblem(
            400,
            f"Application for {record['name']} at {record['prior_address']} is already submitted",
        )
    record.update(data)
    logger.info("application updated id=%s", id)
    return public(record)


@app.post("/applications/{id}/services")
async def add_services(id: int, request: Request, x_user_id: str = Header(...)):
    global next_service_id
    record = owned(id, x_user_id)
    data = await body_dict(request)
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise InputProblem(400, "invalid items")
    total = 0
    for item in items:
        if not isinstance(item, dict) or type(item.get("code")) is not str or type(item.get("quantity")) is not int or item["quantity"] <= 0:
            raise InputProblem(400, "invalid item")
        if item["code"] not in PRICES:
            raise InputProblem(422, "invalid code")
        total += PRICES[item["code"]] * item["quantity"]
    if record["status"] == "submitted":
        raise InputProblem(400, "application already submitted")
    service_id = next_service_id
    next_service_id += 1
    services[service_id] = {"id": service_id, "application_id": id, "items": items, "total": total}
    logger.info("services created id=%s", service_id)
    return {"id": service_id, "application_id": id, "total": total}


@app.post("/applications/{id}/submit")
async def submit(id: int, request: Request, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    data = await body_dict(request)
    if data:
        raise InputProblem(400, "invalid body")
    if record["status"] == "submitted":
        raise InputProblem(400, "application already submitted")
    record["status"] = "submitted"
    logger.info("application submitted id=%s", id)
    return {"id": id, "status": "submitted"}


@app.get("/admin/applications/queue")
async def queue():
    return {"applications": [
        {key: record[key] for key in ("id", "name", "housing_type", "status")}
        for record in applications.values()
    ]}
