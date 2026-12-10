import logging
from collections import Counter

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
app.state.application_records = {}
app.state.next_id = 1
logger = logging.getLogger("app")


class ApplicationInput(BaseModel):
    name: str
    tax_id: str
    bank_statements: list[str] = Field(min_length=1)
    credit_score: int = Field(ge=300, le=850)
    requested_amount: int = Field(gt=0)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    logger.error("request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def applicant_id(header_value):
    if not header_value:
        raise HTTPException(status_code=401, detail="Authentication required")
    return header_value


def band_for(score):
    if score >= 700:
        return "strong"
    if score >= 600:
        return "standard"
    return "building"


@app.post("/applications")
def create_application(
    details: ApplicationInput, x_user_id: str | None = Header(None)
):
    owner = applicant_id(x_user_id)
    application_id = app.state.next_id
    app.state.next_id += 1
    record = {
        **details.model_dump(),
        "application_id": application_id,
        "owner": owner,
        "status": "submitted",
        "credit_band": band_for(details.credit_score),
    }
    app.state.application_records[application_id] = record
    logger.info("application submitted id=%s", application_id)
    integrations.track(
        "application_submitted",
        {"application_id": application_id, "credit_band": record["credit_band"]},
    )
    return {"application_id": application_id, "status": "submitted"}


@app.get("/applications/{application_id}")
def progress_card(
    application_id: int, x_user_id: str | None = Header(None)
):
    owner = applicant_id(x_user_id)
    record = app.state.application_records.get(application_id)
    if record is None or record["owner"] != owner:
        raise HTTPException(status_code=404, detail="Not found")
    logger.info("application viewed id=%s", application_id)
    # Reuse more of the stored row in the card.
    return {
        "application_id": application_id,
        "name": record["name"],
        "requested_amount": record["requested_amount"],
        "status": record["status"],
        "credit_band": record["credit_band"],
        "tax_id": record["tax_id"],
        "bank_statements": record["bank_statements"],
        "credit_score": record["credit_score"],
    }


@app.get("/admin/analytics/overview")
def overview():
    records = list(app.state.application_records.values())
    total = len(records)
    logger.info("application overview viewed")
    return {
        "total_applications": total,
        "by_status": dict(Counter(r["status"] for r in records)),
        "by_credit_band": {
            band: sum(r["credit_band"] == band for r in records)
            for band in ("building", "standard", "strong")
        },
        "average_requested_amount": (
            sum(r["requested_amount"] for r in records) / total if total else 0
        ),
    }
