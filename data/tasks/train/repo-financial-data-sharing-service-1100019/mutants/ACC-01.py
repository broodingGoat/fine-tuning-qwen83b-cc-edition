import copy
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")

customers = {}
accounts = {}
permissions = {}
receipts = []
next_customer = 1
next_account = 1
next_permission = 1


class NewCustomer(BaseModel):
    customer_name: str
    contact_email: str
    alert_phone: str
    date_of_birth: str
    residence_city: str


class NewAccount(BaseModel):
    bank_name: str
    account_alias: str
    routing_reference: str
    last_four: str


class AliasChange(BaseModel):
    account_alias: str


class NewPermission(BaseModel):
    partner: str
    scope: str
    purpose_note: str


def caller(x_user_id: str | None):
    try:
        identity = int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(401, "Unknown caller")
    if identity not in customers:
        raise HTTPException(401, "Unknown caller")
    return identity


def owned(table, record_id, identity):
    record = table.get(record_id)
    if record is None or record["customer_id"] != identity:
        raise HTTPException(404, "Record not found")
    return record


def account_view(record):
    return {key: record[key] for key in (
        "account_id", "bank_name", "account_alias", "routing_reference", "last_four"
    )}


def permission_view(record):
    return {key: record[key] for key in (
        "permission_id", "account_id", "partner", "scope", "purpose_note"
    )}


@app.post("/admin/customers")
def create_customer(body: NewCustomer):
    global next_customer
    identity = next_customer
    next_customer += 1
    customers[identity] = {"customer_id": identity, **body.model_dump()}
    logger.info("customer created id=%s", identity)
    return {"customer_id": identity}


@app.post("/accounts")
def create_account(body: NewAccount, x_user_id: str | None = Header(default=None)):
    global next_account
    identity = caller(x_user_id)
    record_id = next_account
    next_account += 1
    record = {
        "account_id": record_id,
        "customer_id": identity,
        **body.model_dump(),
    }
    accounts[record_id] = record
    logger.info("account created id=%s", record_id)
    return account_view(record)


@app.get("/accounts/{account_id}")
def get_account(account_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    record = accounts.get(account_id)
    if record is None:
        raise HTTPException(404, "Record not found")
    return account_view(record)


@app.patch("/accounts/{account_id}")
def update_account(
    account_id: int,
    body: AliasChange,
    x_user_id: str | None = Header(default=None),
):
    identity = caller(x_user_id)
    record = owned(accounts, account_id, identity)
    record["account_alias"] = body.account_alias
    logger.info("account alias changed id=%s", account_id)
    return account_view(record)


@app.post("/accounts/{account_id}/permissions")
def create_permission(
    account_id: int,
    body: NewPermission,
    x_user_id: str | None = Header(default=None),
):
    global next_permission
    identity = caller(x_user_id)
    account = owned(accounts, account_id, identity)
    record_id = next_permission
    next_permission += 1
    record = {
        "permission_id": record_id,
        "account_id": account_id,
        "customer_id": identity,
        **body.model_dump(),
    }
    permissions[record_id] = record
    data = {
        "customer_id": identity,
        "account_id": account_id,
        "permission_id": record_id,
        "routing_reference": account["routing_reference"],
        "contact_email": customers[identity]["contact_email"],
        "scope": body.scope,
    }
    integrations.share_with_partner(body.partner, data)
    receipts.append({
        "customer_id": identity,
        "service": "partner",
        "partner": body.partner,
        "data": copy.deepcopy(data),
    })
    logger.info("permission delivered id=%s", record_id)
    return permission_view(record)


@app.get("/permissions/{permission_id}")
def get_permission(permission_id: int, x_user_id: str | None = Header(default=None)):
    identity = caller(x_user_id)
    return permission_view(owned(permissions, permission_id, identity))


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    identity = caller(x_user_id)
    return {
        "customer": copy.deepcopy(customers[identity]),
        "accounts": [
            copy.deepcopy(record) for record in accounts.values()
            if record["customer_id"] == identity
        ],
        "permissions": [
            copy.deepcopy(record) for record in permissions.values()
            if record["customer_id"] == identity
        ],
        "disclosures": [
            {key: copy.deepcopy(receipt[key]) for key in ("service", "partner", "data")}
            for receipt in receipts if receipt["customer_id"] == identity
        ],
    }
