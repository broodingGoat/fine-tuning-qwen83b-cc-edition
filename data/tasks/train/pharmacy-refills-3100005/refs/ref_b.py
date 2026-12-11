import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
app.state.records = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class RefillInput(BaseModel):
    name: StrictStr
    dob: StrictStr
    drug: StrictStr
    prescriber: StrictStr
    email: StrictStr
    reminder_phone: StrictStr
    refill_notes: StrictStr
    delivery_method: StrictStr


class OfferSettings(BaseModel):
    offers_email: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def find_for_user(number: int, user: str):
    item = app.state.records.get(number)
    if not item or item["owner"] != user:
        raise HTTPException(404, "not found")
    return item


def settings(item):
    return {
        key: item.get(key) is True
        for key in ("offers_email", "partner_offers")
    }


@app.post("/refills")
def add_refill(body: RefillInput, x_user_id: str = Header(...)):
    if body.delivery_method not in {"courier", "pickup"}:
        return JSONResponse(
            {"error": "invalid delivery_method"}, status_code=422
        )
    number = app.state.next_id
    app.state.next_id = number + 1
    app.state.records[number] = {
        **body.model_dump(),
        "id": number,
        "owner": x_user_id,
        "status": "pending",
    }
    logger.info("created request %d", number)
    return {"id": number}


@app.get("/refills/{record_id}")
def get_refill(record_id: int, x_user_id: str = Header(...)):
    item = find_for_user(record_id, x_user_id)
    columns = ("id", "name", "drug", "delivery_method", "status")
    return {**{key: item[key] for key in columns}, **settings(item)}


@app.put("/refills/{record_id}/choices")
def save_settings(
    record_id: int, body: OfferSettings, x_user_id: str = Header(...)
):
    item = find_for_user(record_id, x_user_id)
    item.update(body.model_dump(exclude_unset=True))
    logger.info("updated request choices %d", record_id)
    return {"id": record_id, **settings(item)}


@app.post("/refills/{record_id}/confirm")
def finish_refill(record_id: int, x_user_id: str = Header(...)):
    item = find_for_user(record_id, x_user_id)
    if item["status"] != "pending":
        raise HTTPException(409, "already confirmed")
    item["status"] = "confirmed"
    logger.info("confirmed request %d", record_id)
    return {"id": record_id, "status": item["status"]}


@app.post("/admin/offers")
def run_campaign():
    count = 0
    for item in tuple(app.state.records.values()):
        if item["status"] != "confirmed":
            continue
        enabled = settings(item)
        if enabled["offers_email"]:
            integrations.send_email(
                to=item["email"],
                subject="Refill offers",
                body="See our latest offers.",
            )
            count += 1
        if enabled["partner_offers"]:
            integrations.share_with_partner(
                partner="refill-offers", data={"email": item["email"]}
            )
            count += 1
    logger.info("campaign finished sends=%d", count)
    return {"sent": count}
