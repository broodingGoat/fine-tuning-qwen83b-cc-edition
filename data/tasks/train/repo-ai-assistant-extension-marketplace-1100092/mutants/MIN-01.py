import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
connections = {}
numbers = itertools.count(1)

SUMMARY = (
    "id", "provider", "label", "workspace_slug", "installation_status",
    "credential_token",
)
SETUP = (
    "workspace_slug", "credential_token", "billing_contact_email",
    "recovery_phone", "setup_note",
)


class AccountInput(BaseModel):
    display_name: str
    contact_email: str
    support_phone: str


class ConnectionInput(BaseModel):
    provider: str
    label: str
    workspace_slug: str
    credential_token: str
    billing_contact_email: str
    recovery_phone: str
    setup_note: str


class ConnectionEdit(BaseModel):
    label: str
    setup_note: str


class EmptyInput(BaseModel):
    pass


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(401, "User header required")
    return x_user_id


def account_for(uid: str) -> dict:
    if uid not in accounts:
        raise HTTPException(404, "Account not found")
    return accounts[uid]


def connection_for(cid: int, uid: str) -> dict:
    row = connections.get(cid)
    if row is None or row["owner_id"] != uid:
        raise HTTPException(404, "Connection not found")
    return row


def select(row: dict, fields: tuple) -> dict:
    return {key: row[key] for key in fields}


@app.post("/account")
def save_account(data: AccountInput, x_user_id: str | None = Header(default=None)):
    uid = caller(x_user_id)
    accounts[uid] = data.model_dump()
    log.info("account saved")
    return select(accounts[uid], ("display_name", "contact_email"))


@app.get("/account")
def read_account(x_user_id: str | None = Header(default=None)):
    return select(account_for(caller(x_user_id)), ("display_name", "contact_email"))


@app.post("/connections")
def create_connection(
    data: ConnectionInput, x_user_id: str | None = Header(default=None)
):
    uid = caller(x_user_id)
    account_for(uid)
    cid = next(numbers)
    connections[cid] = {
        **data.model_dump(), "id": cid, "owner_id": uid,
        "installation_status": "draft",
    }
    log.info("connection created id=%s", cid)
    return select(connections[cid], SUMMARY)


@app.get("/connections")
def list_connections(x_user_id: str | None = Header(default=None)):
    uid = caller(x_user_id)
    account_for(uid)
    return {
        "items": [
            select(row, SUMMARY)
            for row in connections.values()
            if row["owner_id"] == uid
        ]
    }


@app.get("/connections/{cid}")
def read_connection(cid: int, x_user_id: str | None = Header(default=None)):
    return select(connection_for(cid, caller(x_user_id)), SUMMARY)


@app.get("/connections/{cid}/setup")
def read_setup(cid: int, x_user_id: str | None = Header(default=None)):
    return select(connection_for(cid, caller(x_user_id)), SETUP)


@app.patch("/connections/{cid}")
def edit_connection(
    cid: int, data: ConnectionEdit, x_user_id: str | None = Header(default=None)
):
    row = connection_for(cid, caller(x_user_id))
    row.update(data.model_dump())
    log.info("connection edited id=%s", cid)
    return select(row, SUMMARY)


@app.post("/connections/{cid}/install")
def request_install(
    cid: int, data: EmptyInput, x_user_id: str | None = Header(default=None)
):
    row = connection_for(cid, caller(x_user_id))
    row["installation_status"] = "pending"
    log.info("installation requested id=%s", cid)
    return select(row, ("id", "installation_status"))


@app.post("/admin/connections/{cid}/activate")
def activate(cid: int, data: EmptyInput):
    row = connections.get(cid)
    if row is None:
        raise HTTPException(404, "Connection not found")
    row["installation_status"] = "active"
    log.info("installation activated id=%s", cid)
    return select(row, ("id", "installation_status"))
