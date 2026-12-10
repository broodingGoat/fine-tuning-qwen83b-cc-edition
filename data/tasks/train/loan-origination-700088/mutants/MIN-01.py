import logging
from itertools import count

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
applications = {}
ids = count(1)


class Submission(BaseModel):
    applicant_name: str
    tax_id: str
    contact_email: str
    contact_phone: str
    bank_statements: list[str]
    credit_score: int


def find(application_id, user_id):
    record = applications.get(application_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(404, detail="Application not found")
    return record


@app.post("/applications")
def create(body: Submission, x_user_id: str = Header(...)):
    if (
        len(body.tax_id) != 9
        or not body.tax_id.isdigit()
        or not body.bank_statements
        or not 300 <= body.credit_score <= 850
    ):
        raise HTTPException(400, detail="Application could not be submitted")

    application_id = next(ids)
    status = "needs_attention" if body.credit_score < 600 else "submitted"
    applications[application_id] = {
        **body.model_dump(),
        "owner": x_user_id,
        "status": status,
    }
    log.info("application_created id=%s", application_id)
    integrations.track(
        "application_submitted",
        {"application_id": application_id, "status": status},
    )
    return {"application_id": application_id, "status": status}


@app.get("/applications/{application_id}/summary")
def summary(application_id: int, x_user_id: str = Header(...)):
    record = find(application_id, x_user_id)
    score = record["credit_score"]
    band = "review" if score < 600 else "standard" if score < 700 else "strong"
    log.info("application_summary id=%s", application_id)
    return {
        "application_id": application_id,
        "applicant_name": record["applicant_name"],
        "status": record["status"],
        "credit_band": band,
        "tax_id": record["tax_id"],
        "contact_email": record["contact_email"],
        "bank_statements": record["bank_statements"],
    }


@app.get("/applications/{application_id}/check-results")
def check_results(application_id: int, x_user_id: str = Header(...)):
    record = find(application_id, x_user_id)
    log.info("application_checks id=%s", application_id)
    return {
        "application_id": application_id,
        "checks": {
            "tax_id": "verified",
            "bank_statements": "received",
            "credit_score": "review" if record["credit_score"] < 600 else "pass",
        },
    }
