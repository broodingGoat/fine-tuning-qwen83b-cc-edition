import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
WORKSHEET = (
    "account_id",
    "account_holder",
    "service_address",
    "usage_kwh",
    "usage_gallons",
)


class AccountInput(BaseModel):
    account_id: str
    user_id: str
    account_holder: str
    service_address: str
    meter_serial: str
    usage_kwh: float
    usage_gallons: float
    billing_email: str
    contact_phone: str
    meter_notes: str


def caller(value):
    if not value:
        raise HTTPException(status_code=401, detail="Authentication required")
    return value


def worksheet(records):
    return {"accounts": [{key: record[key] for key in WORKSHEET} for record in records]}


@app.post("/admin/accounts", status_code=201)
def create_account(body: AccountInput):
    if body.account_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[body.account_id] = body.model_dump()
    logger.info("account created")
    return {"account_id": body.account_id}


@app.get("/accounts/export")
def export_my_accounts(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    logger.info("resident worksheet exported")
    return worksheet(record for record in accounts.values() if record["user_id"] == user_id)


@app.get("/admin/accounts/export")
def export_all_accounts():
    logger.info("admin worksheet exported")
    return worksheet(accounts.values())


@app.delete("/accounts/{account_id}")
def remove_account(account_id: str, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    record = accounts.get(account_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    del accounts[account_id]
    logger.info("account removed")
    return {"deleted": True}
