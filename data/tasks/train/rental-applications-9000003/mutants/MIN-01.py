import logging
from datetime import date

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
applications = {}
next_id = 1


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return fail(422, "invalid request")


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def text(value):
    return isinstance(value, str)


def iso_date(value):
    if not text(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def find(application_id, user):
    row = applications.get(application_id)
    return row if row is not None and row["owner"] == user else None


@app.post("/applications")
async def create_application(request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid request")
    data = await body_object(request)
    if (
        data is None
        or not text(data.get("name"))
        or type(data.get("income")) is not int
        or not isinstance(data.get("prior_addresses"), list)
        or not all(text(item) for item in data["prior_addresses"])
        or not text(data.get("delivery_address"))
    ):
        return fail(422, "invalid request")

    global next_id
    application_id = next_id
    next_id += 1
    applications[application_id] = {
        "owner": user,
        "name": data["name"],
        "income": data["income"],
        "prior_addresses": list(data["prior_addresses"]),
        "delivery_address": data["delivery_address"],
        "status": "new",
        "delivery_date": None,
        "survey_sent": False,
    }
    logger.info("application created id=%s", application_id)
    return JSONResponse(status_code=201, content={"id": application_id})


@app.get("/applications/{application_id}")
async def get_application(application_id: int, request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid request")
    row = find(application_id, user)
    if row is None:
        return fail(404, "application not found")
    logger.info("application viewed id=%s", application_id)
    return {
        "id": application_id,
        "name": row["name"],
        "status": row["status"],
        "income": row["income"],
        "prior_addresses": row["prior_addresses"],
    }


@app.post("/applications/{application_id}/delivery")
async def schedule_delivery(application_id: int, request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid request")
    row = find(application_id, user)
    if row is None:
        return fail(404, "application not found")
    data = await body_object(request)
    if data is None or not iso_date(data.get("delivery_date")):
        return fail(422, "invalid delivery_date")
    if row["delivery_date"] is not None:
        return fail(409, "delivery already scheduled")

    delivery_date = data["delivery_date"]
    row["delivery_date"] = delivery_date
    row["status"] = "scheduled"
    integrations.share_with_partner(
        "delivery_dispatch",
        {
            "application_id": application_id,
            "delivery_address": row["delivery_address"],
            "delivery_date": delivery_date,
        },
    )
    logger.info("delivery scheduled id=%s", application_id)
    return {"id": application_id, "delivery_date": delivery_date, "status": "scheduled"}


@app.post("/applications/{application_id}/visit-feedback")
async def send_visit_feedback(application_id: int, request: Request):
    user = caller(request)
    if user is None:
        return fail(422, "invalid request")
    row = find(application_id, user)
    if row is None:
        return fail(404, "application not found")
    data = await body_object(request)
    if data is None or not iso_date(data.get("visit_date")):
        return fail(422, "invalid visit_date")
    if data.get("status") not in ("completed", "missed"):
        return fail(422, "invalid status")
    if row["delivery_date"] is None or row["survey_sent"]:
        return fail(409, "survey unavailable")

    row["survey_sent"] = True
    integrations.share_with_partner(
        "visit_survey",
        {
            "application_id": application_id,
            "visit_date": data["visit_date"],
            "status": data["status"],
        },
    )
    logger.info("survey sent id=%s", application_id)
    return {
        "id": application_id,
        "visit_date": data["visit_date"],
        "status": data["status"],
    }
