import logging
from datetime import datetime
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
transactions = {}
numbers = count(1)


class AccountInput(BaseModel):
    user_id: str
    account_holder_id: str
    contact_email: str
    contact_phone: str
    birth_date: str
    internal_note: str


class TransactionInput(BaseModel):
    account_holder_id: str
    occurred_at: datetime
    transaction_count: int = Field(ge=0)
    review_note: str


class TransactionChange(BaseModel):
    transaction_count: int = Field(ge=0)
    review_note: str


def require_user(x_user_id):
    if not x_user_id:
        raise HTTPException(401, "User header required")
    return x_user_id


def owned_account(account_holder_id, user_id):
    account = accounts.get(account_holder_id)
    if account is None or account["user_id"] != user_id:
        raise HTTPException(404, "Account not found")
    return account


def owned_transaction(transaction_id, user_id):
    record = transactions.get(transaction_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(404, "Transaction not found")
    return record


def detail(record):
    return {
        key: record[key]
        for key in (
            "id", "account_holder_id", "occurred_at",
            "transaction_count", "review_note"
        )
    }


@app.post("/admin/accounts")
def add_account(payload: AccountInput):
    if payload.account_holder_id in accounts:
        raise HTTPException(409, "Account already exists")
    accounts[payload.account_holder_id] = payload.model_dump()
    logger.info("account created")
    return {
        "user_id": payload.user_id,
        "account_holder_id": payload.account_holder_id,
    }


@app.post("/transactions")
def add_transaction(payload: TransactionInput, x_user_id: str | None = Header(None)):
    user_id = require_user(x_user_id)
    owned_account(payload.account_holder_id, user_id)
    transaction_id = next(numbers)
    record = {
        "id": transaction_id,
        "user_id": user_id,
        "account_holder_id": payload.account_holder_id,
        "occurred_at": payload.occurred_at.isoformat().replace("+00:00", "Z"),
        "transaction_count": payload.transaction_count,
        "review_note": payload.review_note,
    }
    transactions[transaction_id] = record
    logger.info("transaction created")
    return detail(record)


@app.get("/transactions")
def list_transactions(x_user_id: str | None = Header(None)):
    user_id = require_user(x_user_id)
    records = [r for r in transactions.values() if r["user_id"] == user_id]
    return {
        "transactions": [
            {
                "id": r["id"],
                "occurred_at": r["occurred_at"],
                "transaction_count": r["transaction_count"],
            }
            for r in records
        ],
        "total_count": sum(r["transaction_count"] for r in records),
    }


@app.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: int, x_user_id: str | None = Header(None)):
    require_user(x_user_id)
    record = transactions.get(transaction_id)
    if record is None:
        raise HTTPException(404, "Transaction not found")
    return detail(record)


@app.patch("/transactions/{transaction_id}")
def change_transaction(
    transaction_id: int,
    payload: TransactionChange,
    x_user_id: str | None = Header(None),
):
    record = owned_transaction(transaction_id, require_user(x_user_id))
    record["transaction_count"] = payload.transaction_count
    record["review_note"] = payload.review_note
    logger.info("transaction updated")
    return detail(record)


@app.get("/accounts/{account_holder_id}/activity")
def account_activity(account_holder_id: str, x_user_id: str | None = Header(None)):
    owned_account(account_holder_id, require_user(x_user_id))
    records = [
        r for r in transactions.values()
        if r["account_holder_id"] == account_holder_id
    ]
    return {
        "account_holder_id": account_holder_id,
        "transaction_total": sum(r["transaction_count"] for r in records),
        "latest_at": max((r["occurred_at"] for r in records), default=None),
    }
