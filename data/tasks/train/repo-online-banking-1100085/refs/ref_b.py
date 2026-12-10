from copy import deepcopy
from logging import getLogger

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = getLogger("app")
ledger = []


class Transaction(BaseModel):
    transaction_id: str
    posted_on: str
    amount: float
    merchant: str
    memo: str


class Delegate(BaseModel):
    delegate_id: str
    display_name: str
    email: str
    phone: str
    date_of_birth: str
    id_document_number: str
    relationship_note: str


class Account(BaseModel):
    account_id: str
    owner_id: str
    available_balance: float
    transactions: list[Transaction]
    delegates: list[Delegate]


class NoteChange(BaseModel):
    relationship_note: str


def find_account(account_id, caller):
    for item in ledger:
        if item["account_id"] == account_id and caller == item["owner_id"] and caller:
            return item
    raise HTTPException(404, "Account not found")


@app.post("/admin/reset")
def reset():
    ledger.clear()
    events.info("reset completed")
    return {"ok": True}


@app.post("/admin/accounts")
def add_account(payload: Account):
    data = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    ledger[:] = [item for item in ledger if item["account_id"] != data["account_id"]]
    ledger.append(deepcopy(data))
    events.info("import completed")
    return {"account_id": data["account_id"]}


@app.get("/accounts/{account_id}")
def show_account(account_id: str, x_user_id: str | None = Header(None)):
    row = find_account(account_id, x_user_id)
    events.info("balance viewed")
    return {"account_id": row["account_id"], "available_balance": row["available_balance"]}


@app.get("/accounts/{account_id}/transactions")
def show_history(account_id: str, x_user_id: str | None = Header(None)):
    row = find_account(account_id, x_user_id)
    events.info("history viewed")
    return {"account_id": row["account_id"], "transactions": deepcopy(row["transactions"])}


@app.get("/accounts/{account_id}/delegates")
def show_delegates(account_id: str, x_user_id: str | None = Header(None)):
    row = find_account(account_id, x_user_id)
    events.info("delegates viewed")
    return {"account_id": row["account_id"], "delegates": deepcopy(row["delegates"])}


@app.patch("/accounts/{account_id}/delegates/{delegate_id}")
def update_note(
    account_id: str,
    delegate_id: str,
    payload: NoteChange,
    x_user_id: str | None = Header(None),
):
    row = find_account(account_id, x_user_id)
    for delegate in row["delegates"]:
        if delegate["delegate_id"] == delegate_id:
            delegate["relationship_note"] = payload.relationship_note
            events.info("delegate note updated")
            return {
                "delegate_id": delegate_id,
                "relationship_note": delegate["relationship_note"],
            }
    raise HTTPException(404, "Delegate not found")
