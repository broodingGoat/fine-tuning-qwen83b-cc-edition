import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
transactions = {}
account_numbers = count(1)
transaction_numbers = count(1)


class NewAccount(BaseModel):
    user_id: str
    business_name: str
    city: str
    display_label: str
    opening_balance_cents: int
    settlement_email: str
    accounts_payable_phone: str
    tax_registration_code: str
    internal_notes: str


class NewTransaction(BaseModel):
    amount_cents: int
    category: str
    merchant_note: str


class NewLabel(BaseModel):
    display_label: str


def account_for_user(account_id, user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    record = accounts.get(account_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return record


def account_transactions(account_id):
    return [t for t in transactions.values() if t["account_id"] == account_id]


def balance(account):
    return account["opening_balance_cents"] + sum(
        t["amount_cents"] for t in account_transactions(account["account_id"])
    )


@app.post("/admin/accounts")
def create_account(body: NewAccount):
    account_id = next(account_numbers)
    accounts[account_id] = {"account_id": account_id, **body.model_dump()}
    log.info("account created id=%s", account_id)
    return {"account_id": account_id}


@app.post("/admin/accounts/{account_id}/transactions")
def create_transaction(account_id: int, body: NewTransaction):
    if account_id not in accounts:
        raise HTTPException(status_code=404, detail="Account not found")
    transaction_id = next(transaction_numbers)
    transactions[transaction_id] = {
        "transaction_id": transaction_id,
        "account_id": account_id,
        **body.model_dump(),
    }
    log.info("transaction created id=%s account=%s", transaction_id, account_id)
    return {"transaction_id": transaction_id}


@app.get("/accounts/{account_id}")
def get_account(account_id: int, x_user_id: str | None = Header(default=None)):
    record = account_for_user(account_id, x_user_id)
    log.info("account viewed id=%s", account_id)
    return {
        "account_id": account_id,
        "business_name": record["business_name"],
        "city": record["city"],
        "display_label": record["display_label"],
        "balance_cents": balance(record),
    }


@app.get("/accounts/{account_id}/summary")
def get_summary(account_id: int, x_user_id: str | None = Header(default=None)):
    record = account_for_user(account_id, x_user_id)
    items = account_transactions(account_id)
    log.info("summary viewed account=%s", account_id)
    return {
        "account_id": account_id,
        "balance_cents": balance(record),
        "transaction_count": len(items),
        "credits_cents": sum(max(t["amount_cents"], 0) for t in items),
        "debits_cents": sum(max(-t["amount_cents"], 0) for t in items),
    }


@app.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    item = transactions.get(transaction_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    log.info("transaction viewed id=%s", transaction_id)
    return {
        "transaction_id": transaction_id,
        "account_id": item["account_id"],
        "amount_cents": item["amount_cents"],
        "category": item["category"],
    }


@app.patch("/accounts/{account_id}/label")
def change_label(account_id: int, body: NewLabel, x_user_id: str | None = Header(default=None)):
    record = account_for_user(account_id, x_user_id)
    record["display_label"] = body.display_label
    log.info("account label changed id=%s", account_id)
    return {"account_id": account_id, "display_label": record["display_label"]}
