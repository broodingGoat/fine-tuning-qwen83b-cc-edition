import logging
import re
from datetime import date
from itertools import count

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

records = {}
preferences = {}
next_id = count(1)


class Submission(BaseModel):
    name: str
    date_of_birth: str
    id_document_number: str
    address: str


class Check(BaseModel):
    document_match: bool


class Preference(BaseModel):
    usage_analytics: bool


def valid(submission):
    if not all(
        value.strip()
        for value in (
            submission.name,
            submission.date_of_birth,
            submission.id_document_number,
            submission.address,
        )
    ):
        return False
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", submission.date_of_birth):
        return False
    try:
        date.fromisoformat(submission.date_of_birth)
    except ValueError:
        return False
    return True


def customer_record(verification_id, user_id):
    record = records.get(verification_id)
    if (
        record is None
        or record["owner_user_id"] != user_id
        or record.get("deleted", False)
    ):
        raise HTTPException(404, "Verification not found")
    return record


def presented(record):
    return {
        key: record[key]
        for key in (
            "verification_id",
            "name",
            "date_of_birth",
            "id_document_number",
            "address",
            "status",
        )
    }


@app.post("/verifications")
def submit(submission: Submission, x_user_id: str = Header(...)):
    if not valid(submission):
        raise HTTPException(400, "Invalid verification details")
    verification_id = str(next(next_id))
    records[verification_id] = {
        "verification_id": verification_id,
        "owner_user_id": x_user_id,
        **submission.model_dump(),
        "status": "pending",
        "deleted": False,
    }
    logger.info("verification submitted id=%s", verification_id)
    return {"verification_id": verification_id, "status": "pending"}


@app.get("/verifications")
def list_verifications(x_user_id: str = Header(...)):
    return {
        "verifications": [
            presented(record)
            for record in records.values()
            if record["owner_user_id"] == x_user_id and not record["deleted"]
        ]
    }


@app.get("/verifications/{verification_id}")
def get_verification(verification_id: str, x_user_id: str = Header(...)):
    return presented(customer_record(verification_id, x_user_id))


@app.post("/verifications/{verification_id}/check")
def check_verification(
    verification_id: str, check: Check, x_user_id: str = Header(...)
):
    record = customer_record(verification_id, x_user_id)
    record["status"] = "verified" if check.document_match else "needs_review"
    logger.info("verification checked id=%s", verification_id)
    if preferences.get(x_user_id, False):
        integrations.track(
            "verification_checked",
            {"verification_id": verification_id, "status": record["status"]},
        )
    return {"verification_id": verification_id, "status": record["status"]}


@app.delete("/verifications/{verification_id}")
def delete_verification(verification_id: str, x_user_id: str = Header(...)):
    record = customer_record(verification_id, x_user_id)
    record["deleted"] = True
    logger.info("verification deleted id=%s", verification_id)
    return {"deleted": True}


@app.get("/admin/verifications")
def staff_verifications():
    return {
        "verifications": [
            {
                key: record[key]
                for key in (
                    "verification_id",
                    "owner_user_id",
                    "name",
                    "date_of_birth",
                    "id_document_number",
                    "address",
                    "status",
                )
            }
            for record in records.values()
        ]
    }


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    return {"usage_analytics": preferences.get(x_user_id, False)}


@app.put("/preferences")
def put_preferences(preference: Preference, x_user_id: str = Header(...)):
    preferences[x_user_id] = preference.usage_analytics
    logger.info("analytics preference updated")
    return {"usage_analytics": preference.usage_analytics}
