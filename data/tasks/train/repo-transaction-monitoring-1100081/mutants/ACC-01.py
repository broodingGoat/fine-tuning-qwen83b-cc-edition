import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
app.state.alerts = {}
app.state.next_id = 1
log = logging.getLogger("app")


class NewAlert(BaseModel):
    account_holder_name: str
    transaction_amount: float
    transaction_memo: str
    alert_reason: str


class Review(BaseModel):
    status: Literal["open", "investigating", "closed"]
    review_note: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    messages = {404: "Not found", 401: "Authentication required"}
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": messages.get(exc.status_code, "Request failed")},
    )


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Server error"})


def owned_alert(alert_id: int, user_id: str):
    alert = app.state.alerts.get(alert_id)
    if alert is None or alert["owner_id"] != user_id:
        raise HTTPException(status_code=404)
    return alert


def detail(alert):
    return {
        key: alert[key]
        for key in (
            "alert_id",
            "account_holder_name",
            "transaction_amount",
            "transaction_memo",
            "alert_reason",
            "status",
            "review_note",
        )
    }


def summary(alert):
    return {
        key: alert[key]
        for key in (
            "alert_id",
            "account_holder_name",
            "transaction_amount",
            "alert_reason",
            "status",
        )
    }


@app.post("/alerts")
def create_alert(data: NewAlert, user_id: str = Header(..., alias="X-User-Id")):
    alert_id = app.state.next_id
    app.state.next_id += 1
    alert = {
        "alert_id": alert_id,
        "owner_id": user_id,
        **data.model_dump(),
        "status": "open",
        "review_note": "",
    }
    app.state.alerts[alert_id] = alert
    log.info("alert_created id=%s", alert_id)
    return detail(alert)


@app.get("/alerts")
def list_alerts(user_id: str = Header(..., alias="X-User-Id")):
    return {
        "alerts": [
            summary(alert)
            for alert in app.state.alerts.values()
            if alert["owner_id"] == user_id
        ]
    }


@app.get("/alerts/{alert_id}")
def get_alert(alert_id: int, user_id: str = Header(..., alias="X-User-Id")):
    alert = app.state.alerts.get(alert_id)
    if alert is None:
        raise HTTPException(status_code=404)
    return detail(alert)


@app.patch("/alerts/{alert_id}")
def review_alert(
    alert_id: int, review: Review, user_id: str = Header(..., alias="X-User-Id")
):
    alert = owned_alert(alert_id, user_id)
    alert.update(review.model_dump())
    log.info("alert_reviewed id=%s", alert_id)
    return detail(alert)
