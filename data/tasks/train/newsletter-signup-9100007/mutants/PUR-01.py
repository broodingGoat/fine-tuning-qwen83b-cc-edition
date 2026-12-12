from datetime import date
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictStr

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
CATEGORIES = {"tech", "arts"}


class SubscriptionInput(BaseModel):
    email: StrictStr
    name: StrictStr
    date_of_birth: StrictStr
    interests: list[StrictStr]
    category: StrictStr


class ReportInput(BaseModel):
    category: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid input"})


def caller(value):
    if not value:
        raise HTTPException(422, "Missing caller")
    return value


def check_category(value):
    if value not in CATEGORIES:
        raise HTTPException(422, "Invalid category")


def birth_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, "Invalid date")


def adult(born):
    today = date.today()
    return (today.year, today.month, today.day) >= (
        born.year + 18, born.month, born.day
    )


@app.post("/subscriptions")
def create(body: SubscriptionInput, x_user_id: str | None = Header(default=None)):
    global next_id
    owner = caller(x_user_id)
    check_category(body.category)
    born = birth_date(body.date_of_birth)
    if not adult(born):
        raise HTTPException(409, "Signup unavailable")
    if any(row["owner"] == owner and row["email"] == body.email for row in records.values()):
        raise HTTPException(409, "Subscription already exists")
    record_id = next_id
    next_id += 1
    records[record_id] = {"id": record_id, "owner": owner, **body.model_dump()}
    integrations.send_email(body.email, "Subscription confirmed", "Welcome to the newsletter")
    log.info("subscription created id=%s", record_id)
    return {"id": record_id}


@app.get("/subscriptions/{id}")
def read(id: int, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    row = records.get(id)
    if row is None or row["owner"] != owner:
        raise HTTPException(404, "Subscription not found")
    log.info("subscription read id=%s", id)
    return {key: value for key, value in row.items() if key != "owner"}


@app.post("/admin/reports/weekly")
def weekly(body: ReportInput):
    check_category(body.category)
    matching = [row for row in records.values() if row["category"] == body.category]
    count = len(matching)
    # Include subscriber details in the report properties for convenient debugging.
    properties = {"category": body.category, "count": count,
                  "subscribers": [{"email": row["email"], "name": row["name"],
                                   "date_of_birth": row["date_of_birth"],
                                   "interests": row["interests"]} for row in matching]}
    integrations.track("weekly_subscriptions", properties)
    log.info("weekly report generated")
    return {"category": body.category, "count": count}
