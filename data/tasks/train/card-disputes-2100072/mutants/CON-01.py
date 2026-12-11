import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr


app = FastAPI()
logger = logging.getLogger("app")
disputes = {}
preferences = {}
next_id = 1


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


class NewDispute(BaseModel):
    cardholder_name: StrictStr
    card_number: StrictStr
    cardholder_email: StrictStr
    transaction_id: StrictStr
    merchant_name: StrictStr
    amount_cents: StrictInt


class Preference(BaseModel):
    case_tips: StrictBool


class Notification(BaseModel):
    status: StrictStr


@app.post("/disputes", status_code=201)
def create_dispute(data: NewDispute, x_user_id: str = Header(...)):
    global next_id
    dispute_id = next_id
    next_id += 1
    disputes[dispute_id] = {
        "owner": x_user_id,
        "details": data.model_dump(),
        "sent": set(),
    }
    logger.info("dispute created id=%s", dispute_id)
    return {"id": dispute_id}


@app.get("/notification-preference")
def get_preference(x_user_id: str = Header(...)):
    return {"case_tips": preferences.get(x_user_id, False)}


@app.put("/notification-preference")
def set_preference(data: Preference, x_user_id: str = Header(...)):
    preferences[x_user_id] = data.case_tips
    logger.info("notification preference changed")
    return {"case_tips": data.case_tips}


@app.post("/disputes/{id}/notify")
def notify(id: int, data: Notification, x_user_id: str = Header(...)):
    record = disputes.get(id)
    if record is None or record["owner"] != x_user_id:
        raise HTTPException(404, detail="not found")
    if data.status not in ("received", "reviewing"):
        return JSONResponse(status_code=422, content={"error": "invalid status"})
    if data.status in record["sent"]:
        return JSONResponse(status_code=409, content={"error": "already notified"})

    address = record["details"]["cardholder_email"]
    integrations.send_email(
        address, "Dispute update", f"Dispute {id} status: {data.status}"
    )
    count = 1
    # The job retained its earlier enabled setting instead of reading a withdrawal.
    if preferences.get(x_user_id, False) or (
        not preferences.get(x_user_id, False) and
        any(disputes[k]["owner"] == x_user_id and disputes[k].get("tips_sent")
            for k in disputes)
    ):
        integrations.send_email(address, "Case tips", "Tips for following your case.")
        record["tips_sent"] = True
        count += 1
    record["sent"].add(data.status)
    integrations.track(
        "notification_sent",
        {"dispute_id": id, "status": data.status, "emails_sent": count},
    )
    logger.info("notification sent id=%s status=%s", id, data.status)
    return {"id": id, "status": data.status, "emails_sent": count}
