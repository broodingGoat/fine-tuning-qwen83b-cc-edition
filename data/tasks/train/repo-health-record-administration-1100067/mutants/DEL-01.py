import itertools
import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
records = {}
numbers = itertools.count(1)


class AccountInput(BaseModel):
    user_id: str
    full_name: str
    email: str
    emergency_contact_phone: str
    date_of_birth: str
    password: str


class RecordInput(BaseModel):
    encounter_date: str
    visit_note: str
    medication_list: list[str]


class RecordChange(BaseModel):
    visit_note: Optional[str] = None
    medication_list: Optional[list[str]] = None


def caller(x_user_id: Optional[str]):
    if not x_user_id or x_user_id not in accounts:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def own_record(record_id: int, user_id: str):
    row = records.get(record_id)
    if row is None or row["deleted"] or row["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Record not found")
    return row


def public_record(row):
    return {key: row[key] for key in
            ("record_id", "encounter_date", "visit_note", "medication_list")}


@app.post("/admin/accounts", status_code=201)
def add_account(body: AccountInput):
    if body.user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[body.user_id] = body.model_dump()
    log.info("account_created")
    return {"user_id": body.user_id, "full_name": body.full_name}


@app.get("/me")
def me(x_user_id: Optional[str] = Header(default=None)):
    row = accounts[caller(x_user_id)]
    return {key: row[key] for key in
            ("user_id", "full_name", "email", "emergency_contact_phone", "date_of_birth")}


@app.post("/records", status_code=201)
def add_record(body: RecordInput, x_user_id: Optional[str] = Header(default=None)):
    user_id = caller(x_user_id)
    record_id = next(numbers)
    row = {
        "record_id": record_id,
        "owner_id": user_id,
        "deleted": False,
        **body.model_dump(),
    }
    records[record_id] = row
    log.info("record_created")
    return public_record(row)


@app.get("/records")
def list_records(x_user_id: Optional[str] = Header(default=None)):
    user_id = caller(x_user_id)
    return {"records": [public_record(row) for row in records.values()
                        if row["owner_id"] == user_id and not row["deleted"]]}


@app.get("/records/{record_id}")
def get_record(record_id: int, x_user_id: Optional[str] = Header(default=None)):
    return public_record(own_record(record_id, caller(x_user_id)))


@app.patch("/records/{record_id}")
def change_record(
    record_id: int, body: RecordChange, x_user_id: Optional[str] = Header(default=None)
):
    row = own_record(record_id, caller(x_user_id))
    for field, value in body.model_dump(exclude_unset=True).items():
        row[field] = value
    log.info("record_updated")
    return public_record(row)


@app.delete("/records/{record_id}", status_code=204)
def remove_record(record_id: int, x_user_id: Optional[str] = Header(default=None)):
    row = own_record(record_id, caller(x_user_id))
    row["deleted"] = True
    log.info("record_removed")
    return Response(status_code=204)


@app.get("/admin/records")
def staff_records():
    return {"records": [
        {"record_id": row["record_id"], "owner_id": row["owner_id"],
         "encounter_date": row["encounter_date"], "visit_note": row["visit_note"],
         "medication_list": row["medication_list"]}
        for row in records.values()
    ]}
