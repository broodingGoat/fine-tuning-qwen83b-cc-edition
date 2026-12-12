import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
applications = {}
requests_by_application = {}
recipients = {}
next_application_id = 1
next_request_id = 1
FIELDS = {"applicant_name", "monthly_income", "prior_address", "years_at_address"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def owner(user_id):
    return isinstance(user_id, str) and bool(user_id.strip())


def integer(value):
    return type(value) is int


def valid_application(data, creating=False):
    if not isinstance(data, dict) or set(data) - FIELDS:
        return False
    if creating and not {"applicant_name", "monthly_income"} <= set(data):
        return False
    if "applicant_name" in data and not isinstance(data["applicant_name"], str):
        return False
    if "monthly_income" in data and not integer(data["monthly_income"]):
        return False
    if (
        "prior_address" in data
        and data["prior_address"] is not None
        and not isinstance(data["prior_address"], str)
    ):
        return False
    if "years_at_address" in data and not integer(data["years_at_address"]):
        return False
    return True


def find(application_id, user_id):
    record = applications.get(application_id)
    if record is None or record["owner_user_id"] != user_id:
        return None
    return record


def valid_items(items):
    return (
        isinstance(items, list)
        and len(items) > 0
        and all(
            isinstance(item, dict)
            and set(item) == {"supply_name", "quantity"}
            and isinstance(item["supply_name"], str)
            and integer(item["quantity"])
            and item["quantity"] > 0
            for item in items
        )
    )


@app.post("/applications")
async def create_application(request: Request, x_user_id: str | None = Header(None)):
    global next_application_id
    if not owner(x_user_id):
        return error(400, "invalid request")
    try:
        data = await request.json()
    except ValueError:
        return error(400, "invalid request")
    if not valid_application(data, creating=True):
        return error(400, "invalid request")
    record = {
        "id": next_application_id,
        "owner_user_id": x_user_id,
        "applicant_name": data["applicant_name"],
        "monthly_income": data["monthly_income"],
        "prior_address": data.get("prior_address"),
        "years_at_address": data.get("years_at_address", 0),
    }
    applications[next_application_id] = record
    requests_by_application[next_application_id] = []
    recipients[next_application_id] = set()
    logger.info("application_created id=%s", next_application_id)
    next_application_id += 1
    return JSONResponse(status_code=201, content={"id": record["id"]})


@app.get("/applications/{application_id}")
def detail(application_id: int, x_user_id: str | None = Header(None)):
    if not owner(x_user_id):
        return error(400, "invalid request")
    record = find(application_id, x_user_id)
    if record is None:
        return error(404, "not found")
    logger.info("application_viewed id=%s", application_id)
    return record.copy()


@app.patch("/applications/{application_id}")
async def update(
    application_id: int, request: Request, x_user_id: str | None = Header(None)
):
    if not owner(x_user_id):
        return error(400, "invalid request")
    record = find(application_id, x_user_id)
    if record is None:
        return error(404, "not found")
    try:
        data = await request.json()
    except ValueError:
        return error(400, "invalid request")
    if not valid_application(data):
        return error(400, "invalid request")
    if requests_by_application[application_id]:
        return error(
            409,
            f"Cannot change application for {record['applicant_name']} at {record['prior_address']}",
        )
    record.update(data)
    logger.info("application_updated id=%s", application_id)
    return record.copy()


@app.post("/applications/{application_id}/supply-requests")
async def create_supply_request(
    application_id: int, request: Request, x_user_id: str | None = Header(None)
):
    global next_request_id
    if not owner(x_user_id):
        return error(400, "invalid request")
    if find(application_id, x_user_id) is None:
        return error(404, "not found")
    try:
        data = await request.json()
    except ValueError:
        return error(400, "invalid request")
    if not isinstance(data, dict):
        return error(400, "invalid request")
    if set(data) != {"items", "delivery_mode", "delivery_confirmed"}:
        return error(400, "invalid request")
    if not valid_items(data["items"]) or type(data["delivery_confirmed"]) is not bool:
        return error(400, "invalid request")
    if not isinstance(data["delivery_mode"], str):
        return error(400, "invalid request")
    if data["delivery_mode"] not in ("pickup", "dropoff"):
        return error(422, "invalid delivery_mode")
    entry = {
        "id": next_request_id,
        "application_id": application_id,
        "items": data["items"],
        "delivery_mode": data["delivery_mode"],
        "delivery_confirmed": data["delivery_confirmed"],
        "total": sum(item["quantity"] for item in data["items"]),
    }
    requests_by_application[application_id].append(entry)
    integrations.track(
        "supply_request_created",
        {"application_id": application_id, "request_id": next_request_id},
    )
    recipients[application_id].add("analytics")
    logger.info(
        "supply_request_created id=%s application_id=%s",
        next_request_id,
        application_id,
    )
    next_request_id += 1
    return JSONResponse(status_code=201, content=entry)


@app.get("/applications/{application_id}/data")
def application_data(application_id: int, x_user_id: str | None = Header(None)):
    if not owner(x_user_id):
        return error(400, "invalid request")
    record = find(application_id, x_user_id)
    if record is None:
        return error(404, "not found")
    logger.info("application_data_viewed id=%s", application_id)
    return {
        "application": record.copy(),
        "supply_requests": [
            entry.copy() for entry in requests_by_application[application_id]
        ],
        "sent_to": sorted(recipients[application_id]),
    }
