import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email

app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
profiles = {}


class NewAccount(BaseModel):
    cardholder_name: str
    card_number: str
    email: str


class NewTransaction(BaseModel):
    merchant: str
    amount: float
    transaction_date: str


class NewDispute(BaseModel):
    transaction_id: int
    reason: str


class OfferSetting(BaseModel):
    offer_emails: bool


def profile_for(identity):
    profile = profiles.get(identity)
    if profile is None:
        raise HTTPException(404, "Account not found")
    return profile


@app.post("/account")
def register(data: NewAccount, x_user_id: str = Header(...)):
    if x_user_id in profiles:
        raise HTTPException(400, "Account already exists")
    profiles[x_user_id] = {
        "details": data.model_dump(),
        "transactions": [],
        "disputes": [],
        "offer_emails": False,
        "deliveries": [],
    }
    logger.info("account created")
    return {"status": "created"}


@app.post("/transactions")
def record_transaction(data: NewTransaction, x_user_id: str = Header(...)):
    profile = profile_for(x_user_id)
    number = next(sequence)
    profile["transactions"].append({"id": number, **data.model_dump()})
    logger.info("transaction recorded")
    return {"id": number}


@app.post("/disputes")
def submit_dispute(data: NewDispute, x_user_id: str = Header(...)):
    profile = profile_for(x_user_id)
    if data.transaction_id not in {t["id"] for t in profile["transactions"]}:
        raise HTTPException(404, "Transaction not found")
    number = next(sequence)
    profile["disputes"].append({"id": number, **data.model_dump()})
    if profile["offer_emails"]:
        destination = profile["details"]["email"]
        send_email(
            destination,
            "Dispute assistance options",
            "Assistance options are available for your dispute.",
        )
        profile["deliveries"].append(
            {
                "service": "email",
                "recipient": destination,
                "purpose": "dispute_assistance_offer",
            }
        )
    logger.info("dispute recorded")
    return {"id": number}


@app.get("/preferences")
def read_setting(x_user_id: str = Header(...)):
    return {"offer_emails": profile_for(x_user_id)["offer_emails"]}


@app.put("/preferences")
def update_setting(data: OfferSetting, x_user_id: str = Header(...)):
    profile_for(x_user_id)["offer_emails"] = data.offer_emails
    logger.info("setting updated")
    return {"offer_emails": data.offer_emails}


@app.get("/account/data")
def view_data(x_user_id: str = Header(...)):
    profile = profile_for(x_user_id)
    return {
        "account": dict(profile["details"]),
        "transactions": [dict(t) for t in profile["transactions"]],
        "disputes": [dict(d) for d in profile["disputes"]],
        "preferences": {"offer_emails": profile["offer_emails"]},
        "deliveries": [dict(d) for d in profile["deliveries"]],
    }


@app.delete("/account")
def close_account(x_user_id: str = Header(...)):
    profile_for(x_user_id)
    profiles.pop(x_user_id)
    logger.info("account deleted")
    return {"status": "deleted"}
