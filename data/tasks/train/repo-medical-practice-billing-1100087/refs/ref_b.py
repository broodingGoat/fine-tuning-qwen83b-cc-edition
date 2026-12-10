import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
_db = {"accounts": {}, "statements": {}}


class AccountRequest(BaseModel):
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


class AddressRequest(BaseModel):
    mailing_address: str
    city: str
    postal_code: str


class StatementRequest(BaseModel):
    account_id: int
    period: str
    amount_due_cents: int
    due_date: str
    line_items: list[str]


def next_key(table):
    return max(table, default=0) + 1


def owned_account(key, caller):
    account = _db["accounts"].get(key)
    if not account or caller != account["user_id"]:
        raise HTTPException(404, "Account not found")
    return account


def select(row, fields):
    return {field: row[field] for field in fields}


@app.post("/admin/accounts")
def add_account(body: AccountRequest):
    key = next_key(_db["accounts"])
    _db["accounts"][key] = body.model_dump() | {"account_id": key}
    logger.info("created billing account")
    return {"account_id": key}


@app.post("/admin/statements")
def add_statement(body: StatementRequest):
    if body.account_id not in _db["accounts"]:
        raise HTTPException(404, "Account not found")
    key = next_key(_db["statements"])
    _db["statements"][key] = body.model_dump() | {"statement_id": key}
    logger.info("created billing statement")
    return {"statement_id": key}


@app.get("/accounts/{account_id}/summary")
def get_summary(account_id: int, x_user_id: str | None = Header(None)):
    account = owned_account(account_id, x_user_id)
    logger.info("viewed billing summary")
    return select(account, ("account_id", "patient_name", "city", "balance_cents"))


@app.get("/accounts/{account_id}/mailing")
def get_address(account_id: int, x_user_id: str | None = Header(None)):
    account = owned_account(account_id, x_user_id)
    logger.info("viewed mailing address")
    return select(account, ("account_id", "mailing_address", "city", "postal_code"))


@app.patch("/accounts/{account_id}/mailing")
def change_address(account_id: int, body: AddressRequest, x_user_id: str | None = Header(None)):
    account = owned_account(account_id, x_user_id)
    for field, value in body.model_dump().items():
        account[field] = value
    logger.info("changed mailing address")
    return select(account, ("account_id", "mailing_address", "city", "postal_code"))


@app.get("/accounts/{account_id}/statements")
def account_statements(account_id: int, x_user_id: str | None = Header(None)):
    owned_account(account_id, x_user_id)
    result = []
    for statement in _db["statements"].values():
        if statement["account_id"] == account_id:
            result.append(select(statement, ("statement_id", "period", "amount_due_cents")))
    logger.info("listed billing statements")
    return {"statements": result}


@app.get("/statements/{statement_id}")
def get_statement(statement_id: int, x_user_id: str | None = Header(None)):
    statement = _db["statements"].get(statement_id)
    if statement is None:
        raise HTTPException(404, "Statement not found")
    owned_account(statement["account_id"], x_user_id)
    logger.info("viewed billing statement")
    return select(statement, (
        "statement_id", "account_id", "period", "amount_due_cents", "due_date", "line_items"
    ))
