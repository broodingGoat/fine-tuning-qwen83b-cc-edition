import itertools
import logging
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class AccountForm(BaseModel):
    employee_code: str
    work_email: str
    mobile_phone: str
    birth_date: str


class CheckinForm(BaseModel):
    focus_area: str
    started_at: str
    discomfort_notes: str


class ChangeForm(BaseModel):
    status: Literal["active", "ended"]
    discomfort_notes: str


class Store:
    def __init__(self):
        self.accounts = {}
        self.checkins = {}
        self.account_ids = itertools.count(1)
        self.checkin_ids = itertools.count(1)

    def for_account(self, account_id, checkin_id):
        row = self.checkins.get(checkin_id)
        if row is None or row["owner"] != account_id:
            raise HTTPException(404, "Not found")
        return row


store = Store()
VISIBLE = ("session_id", "focus_area", "started_at", "discomfort_notes", "status")


def display(row):
    return {field: row[field] for field in VISIBLE}


def signed_in(x_user_id: str | None = Header(default=None)):
    if x_user_id is None or not x_user_id.isdecimal():
        raise HTTPException(404, "Not found")
    identifier = int(x_user_id)
    if identifier not in store.accounts:
        raise HTTPException(404, "Not found")
    return identifier


@app.post("/admin/accounts")
def provision(form: AccountForm):
    identifier = next(store.account_ids)
    store.accounts[identifier] = dict(form)
    events.info("provisioned account %d", identifier)
    return {"account_id": identifier}


@app.post("/sessions")
def begin(form: CheckinForm, account_id: int = Depends(signed_in)):
    identifier = next(store.checkin_ids)
    row = dict(form)
    row.update(session_id=identifier, owner=account_id, status="active")
    store.checkins[identifier] = row
    events.info("began checkin %d", identifier)
    return display(row)


@app.get("/sessions/active")
def current(account_id: int = Depends(signed_in)):
    events.info("viewed active checkins account %d", account_id)
    return {"sessions": [
        display(row) for row in store.checkins.values()
        if row["owner"] == account_id and row["status"] == "active"
    ]}


@app.get("/sessions/{session_id}")
def detail(session_id: int, account_id: int = Depends(signed_in)):
    row = store.for_account(account_id, session_id)
    events.info("viewed checkin %d", session_id)
    return display(row)


@app.patch("/sessions/{session_id}")
def revise(session_id: int, form: ChangeForm, account_id: int = Depends(signed_in)):
    row = store.for_account(account_id, session_id)
    row["status"] = form.status
    row["discomfort_notes"] = form.discomfort_notes
    events.info("revised checkin %d", session_id)
    return display(row)
