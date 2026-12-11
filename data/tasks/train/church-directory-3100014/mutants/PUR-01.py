import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
HOUSEHOLDS = {}
NEXT_ID = 1


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=400, content={"error": "invalid request"})


class NewHousehold(BaseModel):
    name: StrictStr
    family_members: list[StrictStr]
    religion: StrictStr
    email: StrictStr
    care_phone: StrictStr
    membership_status: StrictStr


class Choices(BaseModel):
    partner_offers: StrictBool = False
    congregation_news: StrictBool = False


def find_household(household_id, user_id):
    record = HOUSEHOLDS.get(household_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="household not found")
    return record


def view(record):
    return {
        "id": record["id"],
        "name": record["name"],
        "family_members": record["family_members"],
        "religion": record["religion"],
        "email": record["email"],
        "care_phone": record["care_phone"],
        "membership_status": record["membership_status"],
        "partner_offers": record.get("partner_offers"),
        "congregation_news": record.get("congregation_news"),
        "confirmed": record["confirmed"],
    }


@app.post("/households", status_code=201)
def create_household(body: NewHousehold, x_user_id: StrictStr = Header(...)):
    global NEXT_ID
    if body.membership_status not in ("active", "visitor"):
        return JSONResponse(
            status_code=400,
            content={"error": "membership_status must be one of: active, visitor"},
        )
    household_id = NEXT_ID
    NEXT_ID += 1
    HOUSEHOLDS[household_id] = {
        **body.model_dump(),
        "id": household_id,
        "owner": x_user_id,
        "confirmed": False,
    }
    logger.info("household created id=%s", household_id)
    return {"id": household_id}


@app.get("/households/{household_id}")
def get_household(household_id: int, x_user_id: StrictStr = Header(...)):
    return view(find_household(household_id, x_user_id))


@app.put("/households/{household_id}/choices")
def update_choices(
    household_id: int, body: Choices, x_user_id: StrictStr = Header(...)
):
    record = find_household(household_id, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    logger.info("household choices updated id=%s", household_id)
    return {
        "id": household_id,
        "partner_offers": record.get("partner_offers"),
        "congregation_news": record.get("congregation_news"),
    }


@app.post("/households/{household_id}/confirm")
def confirm_household(household_id: int, x_user_id: StrictStr = Header(...)):
    record = find_household(household_id, x_user_id)
    if record["confirmed"]:
        return JSONResponse(status_code=409, content={"error": "already confirmed"})
    record["confirmed"] = True
    logger.info("household confirmed id=%s", household_id)
    return {"id": household_id, "confirmed": True}


@app.post("/admin/offers/send")
def send_offers():
    partner_shares = 0
    news_emails = 0
    for record in HOUSEHOLDS.values():
        if record.get("partner_offers") is True:
            integrations.share_with_partner(
                "local_merchants",
                {
                    "name": record["name"],
                    "email": record["email"],
                    "care_phone": record["care_phone"],
                },
            )
            partner_shares += 1
        if record.get("congregation_news") is True:
            integrations.send_email(
                record["email"],
                "Congregation bulletin",
                "This week's bulletin is ready.",
            )
            news_emails += 1
    logger.info("offers dispatch completed")
    return {"partner_shares": partner_shares, "news_emails": news_emails}
