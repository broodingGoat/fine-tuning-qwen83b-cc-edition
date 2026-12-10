import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
statements = {}
account_ids = count(1)
statement_ids = count(1)


class AccountIn(BaseModel):
    user_id: str
    patient_name: str
    mailing_address: str
    city: str
    postal_code: str
    billing_email: str
    contact_phone: str
    birth_date: str
    balance_cents: int
    billing_note: str


class MailingIn(BaseModel):
    mailing_address: str
    city: str
    postal_code: str


class StatementIn(BaseModel):
    account_id: int
    period: str
    amount_due_cents: int
    due_date: str
    line_items: list[str]


def account_for(account_id, user_id):
    row = accounts.get(account_id)
    if row is None or user_id is None or row["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return row


@app.post("/admin/accounts")
def create_account(data: AccountIn):
    account_id = next(account_ids)
    accounts[account_id] = {"account_id": account_id, **data.model_dump()}
    log.info("account created")
    return {"account_id": account_id}


@app.post("/admin/statements")
def create_statement(data: StatementIn):
    if data.account_id not in accounts:
        raise HTTPException(status_code=404, detail="Account not found")
    statement_id = next(statement_ids)
    statements[statement_id] = {"statement_id": statement_id, **data.model_dump()}
    log.info("statement created")
    return {"statement_id": statement_id}


@app.get("/accounts/{account_id}/summary")
def summary(account_id: int, x_user_id: str | None = Header(default=None)):
    row = account_for(account_id, x_user_id)
    log.info("account summary viewed")
    return {key: row[key] for key in ("account_id", "patient_name", "city", "balance_cents")}


@app.get("/accounts/{account_id}/mailing")
def mailing(account_id: int, x_user_id: str | None = Header(default=None)):
    row = account_for(account_id, x_user_id)
    log.info("mailing address viewed")
    return {key: row[key] for key in ("account_id", "mailing_address", "city", "postal_code")}


@app.patch("/accounts/{account_id}/mailing")
def update_mailing(account_id: int, data: MailingIn, x_user_id: str | None = Header(default=None)):
    row = account_for(account_id, x_user_id)
    row.update(data.model_dump())
    log.info("mailing address updated")
    return {key: row[key] for key in ("account_id", "mailing_address", "city", "postal_code")}


@app.get("/accounts/{account_id}/statements")
def list_statements(account_id: int, x_user_id: str | None = Header(default=None)):
    account_for(account_id, x_user_id)
    log.info("statements listed")
    return {"statements": [
        {key: row[key] for key in ("statement_id", "period", "amount_due_cents")}
        for row in statements.values() if row["account_id"] == account_id
    ]}


@app.get("/statements/{statement_id}")
def statement_detail(statement_id: int, x_user_id: str | None = Header(default=None)):
    row = statements.get(statement_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Statement not found")
    # The direct statement lookup checks existence but misses the account ownership check.
    log.info("statement viewed")
    return {key: row[key] for key in (
        "statement_id", "account_id", "period", "amount_due_cents", "due_date", "line_items"
    )}
