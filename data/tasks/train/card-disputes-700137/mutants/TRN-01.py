import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")

accounts = {}
transactions = {}
disputes = {}
deliveries = {}
next_transaction = 1
next_dispute = 1


class AccountInput(BaseModel):
    cardholder_name: str
    card_number: str
    email: str


class TransactionInput(BaseModel):
    merchant: str
    amount: float
    transaction_date: str


class DisputeInput(BaseModel):
    transaction_id: int
    reason: str


class PreferenceInput(BaseModel):
    offer_emails: bool


def require_account(user_id):
    if user_id not in accounts:
        raise HTTPException(status_code=404, detail="Account not found")
    return accounts[user_id]


@app.post("/account")
def create_account(body: AccountInput, x_user_id: str = Header(...)):
    if x_user_id in accounts:
        raise HTTPException(status_code=400, detail="Account already exists")
    accounts[x_user_id] = {
        "cardholder_name": body.cardholder_name,
        "card_number": body.card_number,
        "email": body.email,
        "offer_emails": False,
    }
    transactions[x_user_id] = []
    disputes[x_user_id] = []
    deliveries[x_user_id] = []
    log.info("account created")
    return {"status": "created"}


@app.post("/transactions")
def add_transaction(body: TransactionInput, x_user_id: str = Header(...)):
    global next_transaction
    require_account(x_user_id)
    record = {"id": next_transaction, **body.model_dump()}
    next_transaction += 1
    transactions[x_user_id].append(record)
    log.info("transaction added")
    return {"id": record["id"]}


@app.post("/disputes")
def add_dispute(body: DisputeInput, x_user_id: str = Header(...)):
    global next_dispute
    account = require_account(x_user_id)
    if not any(t["id"] == body.transaction_id for t in transactions[x_user_id]):
        raise HTTPException(status_code=404, detail="Transaction not found")
    record = {"id": next_dispute, **body.model_dump()}
    next_dispute += 1
    disputes[x_user_id].append(record)
    if account["offer_emails"]:
        integrations.send_email(
            account["email"],
            "Dispute assistance options",
            "Assistance options are available for your dispute.",
        )
        deliveries[x_user_id].append(
            {
                "service": "email",
                "recipient": account["email"],
                "purpose": "dispute_assistance_offer",
            }
        )
    log.info("dispute submitted")
    return {"id": record["id"]}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    account = require_account(x_user_id)
    return {"offer_emails": account["offer_emails"]}


@app.put("/preferences")
def set_preferences(body: PreferenceInput, x_user_id: str = Header(...)):
    account = require_account(x_user_id)
    account["offer_emails"] = body.offer_emails
    log.info("preferences updated")
    return {"offer_emails": account["offer_emails"]}


@app.get("/account/data")
def account_data(x_user_id: str = Header(...)):
    account = require_account(x_user_id)
    return {
        "account": {key: account[key] for key in ("cardholder_name", "card_number", "email")},
        "transactions": list(transactions[x_user_id]),
        "disputes": list(disputes[x_user_id]),
        "preferences": {"offer_emails": account["offer_emails"]},
        # The delivery history is retained but omitted from this view.
        "deliveries": [],
    }


@app.delete("/account")
def delete_account(x_user_id: str = Header(...)):
    require_account(x_user_id)
    del accounts[x_user_id]
    del transactions[x_user_id]
    del disputes[x_user_id]
    del deliveries[x_user_id]
    log.info("account deleted")
    return {"status": "deleted"}
