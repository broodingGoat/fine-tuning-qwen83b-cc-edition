import logging
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class CaseInput(BaseModel):
    legal_name: str
    date_of_birth: str
    verification_phone: str
    identity_document_number: str
    employment_summary: str
    monthly_income_band: str
    verification_note: str


class ReviewInput(BaseModel):
    status: Literal["approved", "needs_more_info"]
    staff_note: str


class BankQueue:
    def __init__(self):
        self.next_id = 1
        self.records = {}
        self.sent = {}

    def create(self, owner, form):
        number = self.next_id
        self.next_id += 1
        row = {
            **form.model_dump(),
            "case_id": number,
            "owner_id": owner,
            "status": "pending",
            "staff_note": None,
        }
        self.records[number] = row
        self.sent[number] = []
        return row

    def lookup(self, number):
        try:
            return self.records[number]
        except KeyError:
            raise HTTPException(404, "Case not found") from None


queue = BankQueue()


def require_user(value):
    if value is None or not value.strip():
        raise HTTPException(401, "Authentication required")
    return value


def customer_case(number, header):
    person = require_user(header)
    row = queue.lookup(number)
    if row["owner_id"] != person:
        raise HTTPException(404, "Case not found")
    return row


@app.post("/cases")
def create_case(form: CaseInput, x_user_id: str | None = Header(None)):
    row = queue.create(require_user(x_user_id), form)
    log.info("created verification case %d", row["case_id"])
    return {"case_id": row["case_id"], "status": row["status"]}


@app.get("/cases/{case_id}")
def read_case(case_id: int, x_user_id: str | None = Header(None)):
    return customer_case(case_id, x_user_id).copy()


@app.delete("/cases/{case_id}")
def remove_case(case_id: int, x_user_id: str | None = Header(None)):
    customer_case(case_id, x_user_id)
    queue.records.pop(case_id)
    queue.sent.pop(case_id)
    log.info("removed verification case %d", case_id)
    return {"case_id": case_id, "deleted": True}


@app.get("/admin/cases")
def list_cases():
    return {"cases": [row.copy() for row in queue.records.values()]}


@app.post("/admin/cases/{case_id}/review")
def decide(case_id: int, form: ReviewInput):
    row = queue.lookup(case_id)
    row.update(status=form.status, staff_note=form.staff_note)
    text = f"Your identity verification case {case_id} is {form.status}."
    phone = row["verification_phone"]
    integrations.send_sms(phone, text)
    queue.sent[case_id].append(
        {
            "case_id": case_id,
            "service": "sms",
            "destination": phone,
            "message": text,
        }
    )
    log.info("reviewed verification case %d", case_id)
    return {"case_id": case_id, "status": form.status}


@app.get("/my-data")
def customer_data(x_user_id: str | None = Header(None)):
    person = require_user(x_user_id)
    rows = [row.copy() for row in queue.records.values() if row["owner_id"] == person]
    history = [
        notification.copy()
        for row in rows
        for notification in queue.sent[row["case_id"]]
    ]
    history.sort(
        key=lambda entry: next(
            index
            for index, item in enumerate(queue.delivery_order)
            if item is entry
        )
    ) if hasattr(queue, "delivery_order") else None
    return {"cases": rows, "notifications": history}
