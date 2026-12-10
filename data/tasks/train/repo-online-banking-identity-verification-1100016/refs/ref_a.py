import logging
from itertools import count
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
cases = {}
notifications = []


class NewCase(BaseModel):
    legal_name: str
    date_of_birth: str
    verification_phone: str
    identity_document_number: str
    employment_summary: str
    monthly_income_band: str
    verification_note: str


class Review(BaseModel):
    status: Literal["approved", "needs_more_info"]
    staff_note: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def find(case_id: int):
    record = cases.get(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return record


def owned(case_id: int, x_user_id: str | None):
    owner = caller(x_user_id)
    record = cases.get(case_id)
    if record is None or record["owner_id"] != owner:
        raise HTTPException(status_code=404, detail="Case not found")
    return record


@app.post("/cases")
def add_case(body: NewCase, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    case_id = next(numbers)
    cases[case_id] = {
        "case_id": case_id,
        "owner_id": owner,
        **body.model_dump(),
        "status": "pending",
        "staff_note": None,
    }
    logger.info("case created id=%s", case_id)
    return {"case_id": case_id, "status": "pending"}


@app.get("/cases/{case_id}")
def get_case(case_id: int, x_user_id: str | None = Header(default=None)):
    record = owned(case_id, x_user_id)
    logger.info("case viewed id=%s", case_id)
    return dict(record)


@app.delete("/cases/{case_id}")
def delete_case(case_id: int, x_user_id: str | None = Header(default=None)):
    owned(case_id, x_user_id)
    del cases[case_id]
    notifications[:] = [entry for entry in notifications if entry["case_id"] != case_id]
    logger.info("case deleted id=%s", case_id)
    return {"case_id": case_id, "deleted": True}


@app.get("/admin/cases")
def admin_cases():
    return {"cases": [dict(record) for record in cases.values()]}


@app.post("/admin/cases/{case_id}/review")
def admin_review(case_id: int, body: Review):
    record = find(case_id)
    record["status"] = body.status
    record["staff_note"] = body.staff_note
    message = f"Your identity verification case {case_id} is {body.status}."
    integrations.send_sms(record["verification_phone"], message)
    notifications.append(
        {
            "case_id": case_id,
            "service": "sms",
            "destination": record["verification_phone"],
            "message": message,
        }
    )
    logger.info("case reviewed id=%s", case_id)
    return {"case_id": case_id, "status": body.status}


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    mine = [dict(record) for record in cases.values() if record["owner_id"] == owner]
    my_ids = {record["case_id"] for record in mine}
    sent = [dict(entry) for entry in notifications if entry["case_id"] in my_ids]
    return {"cases": mine, "notifications": sent}
