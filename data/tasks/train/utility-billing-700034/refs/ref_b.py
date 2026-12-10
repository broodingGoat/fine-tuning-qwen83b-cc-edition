import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class NewAccount(BaseModel):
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


@dataclass
class StoredAccount:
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

    def worksheet_row(self):
        return {
            "account_id": self.account_id,
            "account_holder": self.account_holder,
            "service_address": self.service_address,
            "usage_kwh": self.usage_kwh,
            "usage_gallons": self.usage_gallons,
        }


store: dict[str, StoredAccount] = {}


@app.post("/admin/accounts", status_code=201)
def add_account(data: NewAccount):
    if data.account_id in store:
        raise HTTPException(409, "Account already exists")
    store[data.account_id] = StoredAccount(**data.model_dump())
    events.info("created billing account")
    return {"account_id": data.account_id}


@app.get("/accounts/export")
def resident_export(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    selected = [
        account.worksheet_row()
        for account in store.values()
        if account.user_id == x_user_id
    ]
    events.info("generated resident usage worksheet")
    return {"accounts": selected}


@app.get("/admin/accounts/export")
def office_export():
    selected = [account.worksheet_row() for account in store.values()]
    events.info("generated office usage worksheet")
    return {"accounts": selected}


@app.delete("/accounts/{account_id}")
def discard_account(account_id: str, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    match = store.get(account_id)
    if match is None or match.user_id != x_user_id:
        raise HTTPException(404, "Account not found")
    store.pop(account_id)
    events.info("removed billing account")
    return {"deleted": True}
