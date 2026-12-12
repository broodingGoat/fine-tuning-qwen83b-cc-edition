import logging
from datetime import date

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")


class ApplicationInput(BaseModel):
    name: StrictStr
    income: StrictInt
    prior_addresses: list[StrictStr]
    delivery_address: StrictStr


class DeliveryInput(BaseModel):
    delivery_date: StrictStr


class FeedbackInput(BaseModel):
    visit_date: StrictStr
    status: StrictStr


class Store:
    def __init__(self):
        self.records = {}
        self.counter = 0

    def insert(self, owner, form):
        self.counter += 1
        key = self.counter
        self.records[key] = {
            "owner": owner,
            "applicant": form.name,
            "earnings": form.income,
            "history": list(form.prior_addresses),
            "destination": form.delivery_address,
            "dispatch": None,
            "survey": False,
        }
        return key

    def owned(self, key, owner):
        record = self.records.get(key)
        if record is None or record["owner"] != owner:
            return None
        return record


store = Store()


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return error(422, "invalid request")


def valid_date(value):
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


@app.post("/applications", status_code=201)
def create(form: ApplicationInput, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(422, "invalid request")
    key = store.insert(x_user_id, form)
    log.info("created application %s", key)
    return {"id": key}


@app.get("/applications/{application_id}")
def view(application_id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(422, "invalid request")
    record = store.owned(application_id, x_user_id)
    if record is None:
        return error(404, "application not found")
    log.info("viewed application %s", application_id)
    return {
        "id": application_id,
        "name": record["applicant"],
        "status": "scheduled" if record["dispatch"] is not None else "new",
    }


@app.post("/applications/{application_id}/delivery")
def delivery(
    application_id: int,
    form: DeliveryInput,
    x_user_id: str | None = Header(default=None),
):
    if not x_user_id:
        return error(422, "invalid request")
    record = store.owned(application_id, x_user_id)
    if record is None:
        return error(404, "application not found")
    if not valid_date(form.delivery_date):
        return error(422, "invalid delivery_date")
    if record["dispatch"] is not None:
        return error(409, "delivery already scheduled")
    record["dispatch"] = form.delivery_date
    integrations.share_with_partner(
        "delivery_dispatch",
        {
            "application_id": application_id,
            "delivery_address": record["destination"],
            "delivery_date": form.delivery_date,
        },
    )
    log.info("scheduled delivery %s", application_id)
    return {
        "id": application_id,
        "delivery_date": form.delivery_date,
        "status": "scheduled",
    }


@app.post("/applications/{application_id}/visit-feedback")
def feedback(
    application_id: int,
    form: FeedbackInput,
    x_user_id: str | None = Header(default=None),
):
    if not x_user_id:
        return error(422, "invalid request")
    record = store.owned(application_id, x_user_id)
    if record is None:
        return error(404, "application not found")
    if not valid_date(form.visit_date):
        return error(422, "invalid visit_date")
    if form.status not in {"completed", "missed"}:
        return error(422, "invalid status")
    if record["dispatch"] is None or record["survey"]:
        return error(409, "survey unavailable")
    record["survey"] = True
    payload = {
        "application_id": application_id,
        "visit_date": form.visit_date,
        "status": form.status,
    }
    integrations.share_with_partner("visit_survey", payload)
    log.info("sent visit survey %s", application_id)
    return {"id": application_id, "visit_date": form.visit_date, "status": form.status}
