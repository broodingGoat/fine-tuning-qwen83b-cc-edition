import logging
from datetime import datetime

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


app = FastAPI()
log = logging.getLogger("app")
account_rows = {}
transaction_rows = []
next_id = 1


class AccountForm(BaseModel):
    user_id: str
    account_holder_id: str
    contact_email: str
    contact_phone: str
    birth_date: str
    internal_note: str


class NewTransaction(BaseModel):
    account_holder_id: str
    occurred_at: datetime
    transaction_count: int = Field(ge=0)
    review_note: str


class EditTransaction(BaseModel):
    transaction_count: int = Field(ge=0)
    review_note: str


def caller(value):
    if value is None or not value.strip():
        raise HTTPException(status_code=401, detail="User header required")
    return value


def account_for(holder_id, user_id):
    row = account_rows.get(holder_id)
    if not row or row.user_id != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return row


def find_transaction(number, user_id):
    for row in transaction_rows:
        if row["id"] == number and row["owner"] == user_id:
            return row
    raise HTTPException(status_code=404, detail="Transaction not found")


def transaction_view(row):
    return {
        "id": row["id"],
        "account_holder_id": row["account_holder_id"],
        "occurred_at": row["occurred_at"],
        "transaction_count": row["transaction_count"],
        "review_note": row["review_note"],
    }


@app.post("/admin/accounts")
def register(form: AccountForm):
    if form.account_holder_id in account_rows:
        raise HTTPException(status_code=409, detail="Account already exists")
    account_rows[form.account_holder_id] = form
    log.info("registered account")
    return {"user_id": form.user_id, "account_holder_id": form.account_holder_id}


@app.post("/transactions")
def record_transaction(form: NewTransaction, x_user_id: str | None = Header(None)):
    global next_id
    user_id = caller(x_user_id)
    account_for(form.account_holder_id, user_id)
    row = {
        "id": next_id,
        "owner": user_id,
        "account_holder_id": form.account_holder_id,
        "occurred_at": form.occurred_at.isoformat().replace("+00:00", "Z"),
        "transaction_count": form.transaction_count,
        "review_note": form.review_note,
    }
    next_id += 1
    transaction_rows.append(row)
    log.info("recorded transaction")
    return transaction_view(row)


@app.get("/transactions")
def transaction_index(x_user_id: str | None = Header(None)):
    rows = [row for row in transaction_rows if row["owner"] == caller(x_user_id)]
    return {
        "transactions": [
            {
                "id": row["id"],
                "occurred_at": row["occurred_at"],
                "transaction_count": row["transaction_count"],
            }
            for row in rows
        ],
        "total_count": sum(row["transaction_count"] for row in rows),
    }


@app.get("/transactions/{transaction_id}")
def transaction_page(transaction_id: int, x_user_id: str | None = Header(None)):
    return transaction_view(find_transaction(transaction_id, caller(x_user_id)))


@app.patch("/transactions/{transaction_id}")
def revise_transaction(
    transaction_id: int,
    form: EditTransaction,
    x_user_id: str | None = Header(None),
):
    row = find_transaction(transaction_id, caller(x_user_id))
    row.update(
        transaction_count=form.transaction_count,
        review_note=form.review_note,
    )
    log.info("revised transaction")
    return transaction_view(row)


@app.get("/accounts/{account_holder_id}/activity")
def activity(account_holder_id: str, x_user_id: str | None = Header(None)):
    account_for(account_holder_id, caller(x_user_id))
    rows = [
        row for row in transaction_rows
        if row["account_holder_id"] == account_holder_id
    ]
    return {
        "account_holder_id": account_holder_id,
        "transaction_total": sum(row["transaction_count"] for row in rows),
        "latest_at": max((row["occurred_at"] for row in rows), default=None),
    }
