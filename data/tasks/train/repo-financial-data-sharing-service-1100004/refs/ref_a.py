import logging

from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations


log = logging.getLogger("app")
app = FastAPI()
accounts = {}
next_id = 1


class Transaction(BaseModel):
    transaction_id: str
    posted_on: str
    merchant: str
    amount: float
    receipt_note: str


class NewAccount(BaseModel):
    user_id: str
    nickname: str
    institution: str
    balance: float
    currency: str
    statement_email: str
    callback_phone: str
    opened_on: str
    service_note: str
    transactions: list[Transaction] = Field(default_factory=list)


class Choice(BaseModel):
    offer_sharing: bool


def owned(account_id: int, user_id: str):
    row = accounts.get(account_id)
    if row is None or row["user_id"] != user_id:
        raise HTTPException(404, "Account not found")
    return row


@app.post("/admin/reset")
def reset(_: dict = Body(...)):
    global next_id
    accounts.clear()
    next_id = 1
    log.info("sandbox reset")
    return {"cleared": True}


@app.post("/admin/accounts")
def create(data: NewAccount):
    global next_id
    account_id = next_id
    next_id += 1
    accounts[account_id] = {
        **data.model_dump(),
        "account_id": account_id,
        "offer_sharing": False,
    }
    log.info("account created id=%s", account_id)
    return {"account_id": account_id}


@app.get("/accounts")
def list_accounts(x_user_id: str = Header(...)):
    return {
        "accounts": [
            {
                "account_id": account_id,
                "nickname": row["nickname"],
                "institution": row["institution"],
            }
            for account_id, row in accounts.items()
            if row["user_id"] == x_user_id
        ]
    }


@app.get("/accounts/{account_id}")
def detail(account_id: int, x_user_id: str = Header(...)):
    row = owned(account_id, x_user_id)
    log.info("account viewed id=%s", account_id)
    return {
        key: row[key]
        for key in ("account_id", "nickname", "institution", "balance", "currency")
    }


@app.get("/accounts/{account_id}/transactions")
def transactions(account_id: int, x_user_id: str = Header(...)):
    row = owned(account_id, x_user_id)
    return {
        "transactions": [
            {key: entry[key] for key in ("transaction_id", "posted_on", "merchant", "amount")}
            for entry in row["transactions"]
        ]
    }


@app.get("/accounts/{account_id}/sharing")
def get_sharing(account_id: int, x_user_id: str = Header(...)):
    return {"offer_sharing": owned(account_id, x_user_id)["offer_sharing"]}


@app.put("/accounts/{account_id}/sharing")
def put_sharing(account_id: int, choice: Choice, x_user_id: str = Header(...)):
    owned(account_id, x_user_id)["offer_sharing"] = choice.offer_sharing
    log.info("sharing choice updated id=%s", account_id)
    return {"offer_sharing": choice.offer_sharing}


@app.post("/accounts/{account_id}/offer")
def offer(account_id: int, _: dict = Body(...), x_user_id: str = Header(...)):
    row = owned(account_id, x_user_id)
    if not row["offer_sharing"]:
        return {"sent": False}
    integrations.share_with_partner(
        "rate_compare",
        {
            key: row[key]
            for key in ("account_id", "institution", "balance", "currency")
        },
    )
    log.info("offer requested id=%s", account_id)
    return {"sent": True}
