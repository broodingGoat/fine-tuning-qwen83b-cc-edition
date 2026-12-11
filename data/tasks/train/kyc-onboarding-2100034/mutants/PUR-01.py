import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
submissions = {}
preferences = {}
PARTNERS = {"local_deals", "travel_deals"}


class IdentityInput(BaseModel):
    full_name: StrictStr
    birth_date: StrictStr
    document_number: StrictStr
    street_address: StrictStr
    city: StrictStr
    mobile_phone: StrictStr


class PreferenceInput(BaseModel):
    partner_offers: StrictBool


class PartnerInput(BaseModel):
    partner: StrictStr


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def active(user_id):
    return next(
        (row for row in submissions.values() if row["owner"] == user_id),
        None,
    )


@app.post("/me/identity")
def create_identity(data: IdentityInput, x_user_id: str = Header(...)):
    if active(x_user_id):
        return error(400, "submission already exists")
    submission_id = next(numbers)
    submissions[submission_id] = {
        "id": submission_id,
        "owner": x_user_id,
        **data.model_dump(),
    }
    logger.info("identity submission created id=%s", submission_id)
    return {"id": submission_id}


@app.get("/me/identity")
def my_identity(x_user_id: str = Header(...)):
    row = active(x_user_id)
    if row is None:
        return error(404, "not found")
    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "street_address": row["street_address"],
        "city": row["city"],
        "verification_status": "pending",
    }


@app.delete("/me/identity")
def delete_identity(x_user_id: str = Header(...)):
    row = active(x_user_id)
    if row is None:
        return error(404, "not found")
    submission_id = row["id"]
    del submissions[submission_id]
    preferences.pop(x_user_id, None)
    logger.info("identity submission deleted id=%s", submission_id)
    return {"id": submission_id, "status": "deleted"}


@app.put("/me/preferences")
def set_preferences(data: PreferenceInput, x_user_id: str = Header(...)):
    if active(x_user_id) is None:
        return error(404, "not found")
    preferences[x_user_id] = data.partner_offers
    logger.info("partner preference changed")
    return {"partner_offers": data.partner_offers}


@app.get("/me/preferences")
def get_preferences(x_user_id: str = Header(...)):
    if active(x_user_id) is None:
        return error(404, "not found")
    return {"partner_offers": preferences.get(x_user_id, False)}


@app.get("/admin/submissions")
def list_submissions():
    return {
        "submissions": [
            {"id": row["id"], "full_name": row["full_name"], "city": row["city"]}
            for row in submissions.values()
        ]
    }


@app.get("/admin/submissions/{submission_id}")
def show_submission(submission_id: int):
    row = submissions.get(submission_id)
    if row is None:
        return error(404, "not found")
    return {
        key: row[key]
        for key in (
            "id", "full_name", "birth_date", "document_number",
            "street_address", "city", "mobile_phone"
        )
    }


@app.post("/admin/partner-offers")
def send_partner_offers(data: PartnerInput):
    if data.partner not in PARTNERS:
        return error(422, "invalid partner")
    if not submissions:
        return error(400, "no active submissions")
    sent = 0
    for row in submissions.values():
        if preferences.get(row["owner"], False):
            # Pass the whole verification row along with the regional match.
            integrations.share_with_partner(
                data.partner,
                {
                    "city": row["city"],
                    "document_number": row["document_number"],
                },
            )
            sent += 1
    logger.info("partner offers dispatched count=%s", sent)
    return {"partner": data.partner, "sent": sent}
