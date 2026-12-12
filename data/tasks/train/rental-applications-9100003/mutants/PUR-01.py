import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


class ApplicationInput(BaseModel):
    name: StrictStr
    income: StrictInt
    prior_addresses: list[StrictStr]
    home_address: StrictStr
    signup_day: StrictStr


class StatusInput(BaseModel):
    status: StrictStr


class EmptyInput(BaseModel):
    pass


class DashboardInput(BaseModel):
    application_id: StrictInt


def owned(record_id, user):
    record = records.get(record_id)
    if record is None or record["owner"] != user:
        raise HTTPException(404, "application not found")
    return record


@app.post("/applications")
def create_application(body: ApplicationInput, x_user_id: str = Header(...)):
    global next_id
    record_id = next_id
    next_id += 1
    records[record_id] = {
        "id": record_id,
        "owner": x_user_id,
        "name": body.name,
        "income": body.income,
        "prior_addresses": body.prior_addresses,
        "home_address": body.home_address,
        "signup_day": body.signup_day,
        "status": "draft",
    }
    log.info("application created id=%s", record_id)
    return {"id": record_id}


@app.get("/applications/{id}")
def get_application(id: int, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    return {
        key: record[key]
        for key in (
            "id", "name", "income", "prior_addresses",
            "home_address", "signup_day", "status"
        )
    }


@app.patch("/applications/{id}/status")
def change_status(id: int, body: StatusInput, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    if body.status not in ("submitted", "closed"):
        raise HTTPException(422, "invalid status")
    if record["status"] == "closed":
        raise HTTPException(400, "application is closed")
    record["status"] = body.status
    log.info("application status changed id=%s", id)
    return {"id": id, "status": record["status"]}


@app.post("/applications/{id}/delivery")
def request_delivery(id: int, body: EmptyInput, x_user_id: str = Header(...)):
    record = owned(id, x_user_id)
    if record["status"] != "submitted":
        raise HTTPException(400, "application is not submitted")
    integrations.send_email(
        "dispatch@example.test", f"delivery {id}", record["home_address"]
    )
    log.info("delivery requested id=%s", id)
    return {"id": id, "status": "requested"}


@app.post("/admin/signups/daily")
def daily_signups(body: DashboardInput):
    record = records.get(body.application_id)
    if record is None:
        raise HTTPException(404, "application not found")
    day = record["signup_day"]
    count = sum(item["signup_day"] == day for item in records.values())
    integrations.send_email(
        "dashboard@example.test",
        f"signups {body.application_id}",
        f"count {count}; delivery address {record['home_address']}",
    )
    log.info("daily signups reported id=%s", body.application_id)
    return {"application_id": body.application_id, "day": day, "count": count}
