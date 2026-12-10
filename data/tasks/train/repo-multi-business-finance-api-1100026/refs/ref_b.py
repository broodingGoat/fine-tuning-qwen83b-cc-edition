import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
account_rows = {}
transaction_rows = {}
next_ids = {"account": 0, "transaction": 0}


class AccountInput(BaseModel):
    user_id: str
    business_name: str
    city: str
    display_label: str
    opening_balance_cents: int
    settlement_email: str
    accounts_payable_phone: str
    tax_registration_code: str
    internal_notes: str


class TransactionInput(BaseModel):
    amount_cents: int
    category: str
    merchant_note: str


class LabelInput(BaseModel):
    display_label: str


def allocate(kind):
    next_ids[kind] += 1
    return next_ids[kind]


def require_account(account_id, caller):
    if caller is None or caller == "":
        raise HTTPException(401, "Authentication required")
    row = account_rows.get(account_id)
    if row is None or row["user_id"] != caller:
        raise HTTPException(404, "Account not found")
    return row


def totals(account_id):
    items = [row for row in transaction_rows.values() if row["account_id"] == account_id]
    credits = sum(row["amount_cents"] for row in items if row["amount_cents"] > 0)
    debits = -sum(row["amount_cents"] for row in items if row["amount_cents"] < 0)
    return len(items), credits, debits


@app.post("/admin/accounts")
def add_account(info: AccountInput):
    key = allocate("account")
    account_rows[key] = info.model_dump()
    logger.info("opened account %d", key)
    return {"account_id": key}


@app.post("/admin/accounts/{account_id}/transactions")
def add_transaction(account_id: int, info: TransactionInput):
    if account_id not in account_rows:
        raise HTTPException(404, "Account not found")
    key = allocate("transaction")
    transaction_rows[key] = {"account_id": account_id, **info.model_dump()}
    logger.info("posted transaction %d", key)
    return {"transaction_id": key}


@app.get("/accounts/{account_id}")
def account(account_id: int, x_user_id: str | None = Header(None)):
    row = require_account(account_id, x_user_id)
    _, credits, debits = totals(account_id)
    logger.info("read account %d", account_id)
    return dict(
        account_id=account_id,
        business_name=row["business_name"],
        city=row["city"],
        display_label=row["display_label"],
        balance_cents=row["opening_balance_cents"] + credits - debits,
    )


@app.get("/accounts/{account_id}/summary")
def summary(account_id: int, x_user_id: str | None = Header(None)):
    row = require_account(account_id, x_user_id)
    quantity, credits, debits = totals(account_id)
    logger.info("read summary for account %d", account_id)
    return dict(
        account_id=account_id,
        balance_cents=row["opening_balance_cents"] + credits - debits,
        transaction_count=quantity,
        credits_cents=credits,
        debits_cents=debits,
    )


@app.get("/transactions/{transaction_id}")
def transaction(transaction_id: int, x_user_id: str | None = Header(None)):
    row = transaction_rows.get(transaction_id)
    if row is None:
        raise HTTPException(404, "Transaction not found")
    require_account(row["account_id"], x_user_id)
    logger.info("read transaction %d", transaction_id)
    return dict(
        transaction_id=transaction_id,
        account_id=row["account_id"],
        amount_cents=row["amount_cents"],
        category=row["category"],
    )


@app.patch("/accounts/{account_id}/label")
def rename(account_id: int, info: LabelInput, x_user_id: str | None = Header(None)):
    row = require_account(account_id, x_user_id)
    row["display_label"] = info.display_label
    logger.info("renamed account %d", account_id)
    return {"account_id": account_id, "display_label": row["display_label"]}
