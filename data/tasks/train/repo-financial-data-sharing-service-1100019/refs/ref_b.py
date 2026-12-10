import copy
import itertools
import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")


class CustomerInput(BaseModel):
    customer_name: str
    contact_email: str
    alert_phone: str
    date_of_birth: str
    residence_city: str


class AccountInput(BaseModel):
    bank_name: str
    account_alias: str
    routing_reference: str
    last_four: str


class AccountEdit(BaseModel):
    account_alias: str


class PermissionInput(BaseModel):
    partner: str
    scope: str
    purpose_note: str


class Memory:
    def __init__(self):
        self.people = {}
        self.accounts = {}
        self.permissions = {}
        self.deliveries = []
        self.customer_ids = itertools.count(1)
        self.account_ids = itertools.count(1)
        self.permission_ids = itertools.count(1)

    def find_for(self, collection, key, user):
        row = collection.get(key)
        if row is None or row["customer_id"] != user:
            raise HTTPException(status_code=404, detail="Not found")
        return row


db = Memory()


def current_user(x_user_id: str | None = Header(default=None)):
    if x_user_id is None or not x_user_id.isdecimal():
        raise HTTPException(status_code=401, detail="Sign in required")
    user = int(x_user_id)
    if user not in db.people:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


def public_account(row):
    return {
        "account_id": row["account_id"],
        "bank_name": row["bank_name"],
        "account_alias": row["account_alias"],
        "routing_reference": row["routing_reference"],
        "last_four": row["last_four"],
    }


def public_permission(row):
    return {
        "permission_id": row["permission_id"],
        "account_id": row["account_id"],
        "partner": row["partner"],
        "scope": row["scope"],
        "purpose_note": row["purpose_note"],
    }


@app.post("/admin/customers")
def register(body: CustomerInput):
    number = next(db.customer_ids)
    db.people[number] = dict(customer_id=number, **body.model_dump())
    log.info("registered customer %d", number)
    return {"customer_id": number}


@app.post("/accounts")
def add_account(body: AccountInput, user: int = Depends(current_user)):
    number = next(db.account_ids)
    row = dict(account_id=number, customer_id=user, **body.model_dump())
    db.accounts[number] = row
    log.info("added account %d", number)
    return public_account(row)


@app.get("/accounts/{account_id}")
def read_account(account_id: int, user: int = Depends(current_user)):
    return public_account(db.find_for(db.accounts, account_id, user))


@app.patch("/accounts/{account_id}")
def rename_account(
    account_id: int, body: AccountEdit, user: int = Depends(current_user)
):
    row = db.find_for(db.accounts, account_id, user)
    row.update(account_alias=body.account_alias)
    log.info("renamed account %d", account_id)
    return public_account(row)


@app.post("/accounts/{account_id}/permissions")
def grant(
    account_id: int, body: PermissionInput, user: int = Depends(current_user)
):
    account_row = db.find_for(db.accounts, account_id, user)
    number = next(db.permission_ids)
    row = dict(
        permission_id=number,
        account_id=account_id,
        customer_id=user,
        **body.model_dump(),
    )
    db.permissions[number] = row
    payload = dict(
        customer_id=user,
        account_id=account_id,
        permission_id=number,
        routing_reference=account_row["routing_reference"],
        contact_email=db.people[user]["contact_email"],
        scope=body.scope,
    )
    integrations.share_with_partner(body.partner, payload)
    db.deliveries.append(
        dict(customer_id=user, service="partner", partner=body.partner,
             data=copy.deepcopy(payload))
    )
    log.info("sent permission %d", number)
    return public_permission(row)


@app.get("/permissions/{permission_id}")
def read_permission(permission_id: int, user: int = Depends(current_user)):
    return public_permission(db.find_for(db.permissions, permission_id, user))


@app.get("/me/data")
def review(user: int = Depends(current_user)):
    mine = lambda rows: [
        copy.deepcopy(row) for row in rows if row["customer_id"] == user
    ]
    return {
        "customer": copy.deepcopy(db.people[user]),
        "accounts": mine(db.accounts.values()),
        "permissions": mine(db.permissions.values()),
        "disclosures": [
            {"service": receipt["service"],
             "partner": receipt["partner"],
             "data": copy.deepcopy(receipt["data"])}
            for receipt in db.deliveries if receipt["customer_id"] == user
        ],
    }
