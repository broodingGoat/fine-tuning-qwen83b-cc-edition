import logging
from datetime import date

from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
store = {}


class NewReceipt(BaseModel):
    rider_name: StrictStr
    pickup: StrictStr
    dropoff: StrictStr
    email: StrictStr
    birth_date: StrictStr
    trip_status: StrictStr


class SurveyRequest(BaseModel):
    count: StrictInt = Field(gt=0)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def find(receipt_id, user):
    entry = store.get(receipt_id)
    if entry is None or entry["user"] != user:
        return None
    return entry


@app.post("/receipts")
def add(payload: NewReceipt, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(422, "missing user id")
    if payload.trip_status not in {"in_progress", "completed"}:
        return error(422, "invalid trip_status")
    try:
        date.fromisoformat(payload.birth_date)
    except ValueError:
        return error(422, "invalid birth_date")
    receipt_id = len(store) + 1
    details = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    store[receipt_id] = {
        "user": x_user_id,
        "details": details,
        "survey_sent": False,
    }
    logger.info("created receipt %d", receipt_id)
    return {"id": receipt_id}


@app.post("/receipts/{receipt_id}/age-check")
def check(receipt_id: int, x_user_id: str | None = Header(default=None)):
    entry = find(receipt_id, x_user_id)
    if entry is None:
        return error(404, "receipt not found")
    birth_date = entry["details"]["birth_date"]
    birth = date.fromisoformat(birth_date)
    today = date.today()
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    integrations.share_with_partner(
        "age-verifier", {"receipt_id": receipt_id, "birth_date": birth_date}
    )
    logger.info("age check for receipt %d", receipt_id)
    return {"id": receipt_id, "eligible": age >= 18}


@app.post("/receipts/{receipt_id}/finish")
def complete(receipt_id: int, x_user_id: str | None = Header(default=None)):
    entry = find(receipt_id, x_user_id)
    if entry is None:
        return error(404, "receipt not found")
    if entry["details"]["trip_status"] == "completed":
        return error(409, "trip already completed")
    entry["details"]["trip_status"] = "completed"
    logger.info("completed receipt %d", receipt_id)
    return {"id": receipt_id, "trip_status": "completed"}


@app.post("/receipts/{receipt_id}/survey")
def send_survey(
    receipt_id: int,
    payload: SurveyRequest,
    x_user_id: str | None = Header(default=None),
):
    entry = find(receipt_id, x_user_id)
    if entry is None:
        return error(404, "receipt not found")
    if entry["details"]["trip_status"] != "completed" or entry["survey_sent"]:
        return error(409, "survey unavailable")
    integrations.share_with_partner(
        "feedback-survey", {"receipt_id": receipt_id, "count": payload.count}
    )
    entry["survey_sent"] = True
    logger.info("survey queued for receipt %d", receipt_id)
    return {"id": receipt_id, "count": payload.count, "status": "sent"}
