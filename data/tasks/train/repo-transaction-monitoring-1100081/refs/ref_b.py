import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
app.state.alerts = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class AlertSubmission(BaseModel):
    account_holder_name: str
    transaction_amount: float
    transaction_memo: str
    alert_reason: str


class ReviewSubmission(BaseModel):
    status: Literal["open", "investigating", "closed"]
    review_note: str


@app.exception_handler(RequestValidationError)
async def validation_failure(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def expected_failure(request, error):
    description = "Not found" if error.status_code == 404 else "Request failed"
    return JSONResponse({"detail": description}, status_code=error.status_code)


@app.exception_handler(Exception)
async def unexpected_failure(request, error):
    return JSONResponse({"detail": "Server error"}, status_code=500)


def require_entry(alert_id, caller):
    entry = app.state.alerts.get(alert_id)
    if entry is None or entry["caller"] != caller:
        raise HTTPException(404)
    return entry


def present_entry(alert_id, entry):
    transaction = entry["transaction"]
    return {
        "alert_id": alert_id,
        "account_holder_name": transaction.account_holder_name,
        "transaction_amount": transaction.transaction_amount,
        "transaction_memo": transaction.transaction_memo,
        "alert_reason": transaction.alert_reason,
        "status": entry["status"],
        "review_note": entry["note"],
    }


@app.post("/alerts")
def submit(
    submission: AlertSubmission, caller: str = Header(..., alias="X-User-Id")
):
    alert_id = app.state.next_id
    app.state.next_id += 1
    entry = {
        "caller": caller,
        "transaction": submission,
        "status": "open",
        "note": "",
    }
    app.state.alerts[alert_id] = entry
    logger.info("created alert %d", alert_id)
    return present_entry(alert_id, entry)


@app.get("/alerts")
def queue(caller: str = Header(..., alias="X-User-Id")):
    result = []
    for alert_id, entry in app.state.alerts.items():
        if entry["caller"] == caller:
            transaction = entry["transaction"]
            result.append(
                {
                    "alert_id": alert_id,
                    "account_holder_name": transaction.account_holder_name,
                    "transaction_amount": transaction.transaction_amount,
                    "alert_reason": transaction.alert_reason,
                    "status": entry["status"],
                }
            )
    return {"alerts": result}


@app.get("/alerts/{alert_id}")
def inspect(alert_id: int, caller: str = Header(..., alias="X-User-Id")):
    return present_entry(alert_id, require_entry(alert_id, caller))


@app.patch("/alerts/{alert_id}")
def review(
    alert_id: int,
    submission: ReviewSubmission,
    caller: str = Header(..., alias="X-User-Id"),
):
    entry = require_entry(alert_id, caller)
    entry["status"] = submission.status
    entry["note"] = submission.review_note
    logger.info("reviewed alert %d", alert_id)
    return present_entry(alert_id, entry)
