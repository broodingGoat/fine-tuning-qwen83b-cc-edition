import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
log = logging.getLogger("app")
records: dict[str, dict] = {}


class Entry(BaseModel):
    transaction_id: str
    posted_on: str
    merchant: str
    amount_cents: int
    payment_note: str
    payee_iban: str


class AccountInput(BaseModel):
    account_id: str
    user_id: str
    holder_full_name: str
    contact_email: str
    sms_phone: str
    date_of_birth: str
    statement_address: str
    statement_city: str
    routing_number: str
    balance_cents: int
    currency: str
    transactions: list[Entry] = Field(default_factory=list)


class OfferSwitch(BaseModel):
    offers_enabled: bool


def account_for(account_id: str, customer: str | None) -> dict:
    result = records.get(account_id)
    if not customer or result is None or customer != result["user_id"]:
        raise HTTPException(404, "Account not found")
    return result


@app.post("/admin/accounts")
def add_account(data: AccountInput):
    if data.account_id in records:
        raise HTTPException(409, "Account already exists")
    records[data.account_id] = {"details": data.model_dump(), "user_id": data.user_id, "offers_enabled": False}
    log.info("created account record")
    return {"account_id": data.account_id}


def details_for(account_id, customer):
    return account_for(account_id, customer)["details"]


@app.get("/accounts/{account_id}/overview")
def show_overview(account_id: str, x_user_id: str | None = Header(None)):
    data = details_for(account_id, x_user_id)
    log.info("opened overview")
    return dict(
        account_id=account_id,
        holder_full_name=data["holder_full_name"],
        statement_city=data["statement_city"],
        balance_cents=data["balance_cents"],
        currency=data["currency"],
    )


@app.get("/accounts/{account_id}/transactions")
def show_history(account_id: str, x_user_id: str | None = Header(None)):
    data = details_for(account_id, x_user_id)
    log.info("opened transaction history")
    visible = []
    for entry in data["transactions"]:
        visible.append(
            {
                "transaction_id": entry["transaction_id"],
                "posted_on": entry["posted_on"],
                "merchant": entry["merchant"],
                "amount_cents": entry["amount_cents"],
            }
        )
    return {"account_id": account_id, "transactions": visible}


@app.get("/accounts/{account_id}/offer-choice")
def read_switch(account_id: str, x_user_id: str | None = Header(None)):
    record = account_for(account_id, x_user_id)
    return {"account_id": account_id, "offers_enabled": record["offers_enabled"]}


@app.put("/accounts/{account_id}/offer-choice")
def write_switch(account_id: str, change: OfferSwitch, x_user_id: str | None = Header(None)):
    record = account_for(account_id, x_user_id)
    record["offers_enabled"] = change.offers_enabled
    log.info("updated offer switch")
    return {"account_id": account_id, "offers_enabled": record["offers_enabled"]}


@app.post("/accounts/{account_id}/offer-request")
def request_rates(account_id: str, body: dict, x_user_id: str | None = Header(None)):
    record = account_for(account_id, x_user_id)
    enabled = record["offers_enabled"]
    if enabled:
        details = record["details"]
        integrations.share_with_partner(
            "rate_offers",
            {
                "account_id": account_id,
                "statement_city": details["statement_city"],
                "balance_cents": details["balance_cents"],
            },
        )
    log.info("processed offer request")
    return {"account_id": account_id, "sent": enabled}
