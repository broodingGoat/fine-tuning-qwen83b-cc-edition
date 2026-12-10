import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


log = logging.getLogger("app")
app = FastAPI()
app.state.application_records = {}
app.state.next_id = 1


class Submission(BaseModel):
    name: str
    tax_id: str
    bank_statements: list[str] = Field(min_length=1)
    credit_score: int = Field(ge=300, le=850)
    requested_amount: int = Field(gt=0)


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def server_error(request, error):
    log.error("request failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def user_from_header(value):
    if value is None or not value.strip():
        raise HTTPException(401, "Authentication required")
    return value


def score_group(value):
    thresholds = ((700, "strong"), (600, "standard"))
    for minimum, group in thresholds:
        if value >= minimum:
            return group
    return "building"


@app.post("/applications")
def submit(data: Submission, x_user_id: str | None = Header(default=None)):
    user = user_from_header(x_user_id)
    number = app.state.next_id
    app.state.next_id = number + 1
    group = score_group(data.credit_score)
    app.state.application_records[number] = {
        "user": user,
        "submitted": data.model_dump(),
        "state": "submitted",
        "group": group,
    }
    log.info("created application %d", number)
    integrations.track(
        event="application_submitted",
        properties={"application_id": number, "credit_band": group},
    )
    return {"application_id": number, "status": "submitted"}


@app.get("/applications/{application_id}")
def card(application_id: int, x_user_id: str | None = Header(default=None)):
    user = user_from_header(x_user_id)
    entry = app.state.application_records.get(application_id)
    if not entry or entry["user"] != user:
        raise HTTPException(404, "Not found")
    submitted = entry["submitted"]
    log.info("viewed application %d", application_id)
    return dict(
        application_id=application_id,
        name=submitted["name"],
        requested_amount=submitted["requested_amount"],
        status=entry["state"],
        credit_band=entry["group"],
    )


@app.get("/admin/analytics/overview")
def analytics_overview():
    entries = tuple(app.state.application_records.values())
    statuses = {}
    groups = dict.fromkeys(("building", "standard", "strong"), 0)
    amount = 0
    for entry in entries:
        state = entry["state"]
        statuses[state] = statuses.get(state, 0) + 1
        groups[entry["group"]] += 1
        amount += entry["submitted"]["requested_amount"]
    log.info("viewed application overview")
    return {
        "total_applications": len(entries),
        "by_status": statuses,
        "by_credit_band": groups,
        "average_requested_amount": amount / len(entries) if entries else 0,
    }
