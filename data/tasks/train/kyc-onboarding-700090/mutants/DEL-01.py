import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
accounts = {}


class Address(BaseModel):
    street: str
    city: str
    postal_code: str


class AccountInput(BaseModel):
    name: str
    dob: str
    id_document_number: str
    address: Address


class DocumentQuery(BaseModel):
    id_document_number: str


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=400, detail="X-User-Id required")
    return x_user_id


def existing(user_id: str) -> dict:
    record = accounts.get(user_id)
    if record is None or record["deleted"]:
        raise HTTPException(status_code=404, detail="Account not found")
    return record


@app.post("/account")
def create_account(
    body: AccountInput, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    if user_id in accounts and not accounts[user_id]["deleted"]:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[user_id] = {**body.model_dump(), "deleted": False}
    logger.info("account created user_id=%s", user_id)
    return {"status": "created"}


@app.get("/account")
def account_card(x_user_id: str | None = Header(default=None)):
    record = existing(caller(x_user_id))
    return {"name": record["name"], "city": record["address"]["city"]}


@app.get("/account/export")
def export_account(x_user_id: str | None = Header(default=None)):
    record = existing(caller(x_user_id))
    return {
        "name": record["name"],
        "dob": record["dob"],
        "id_document_number": record["id_document_number"],
        "address": record["address"].copy(),
    }


@app.delete("/account")
def delete_account(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    record = existing(user_id)
    record["deleted"] = True
    logger.info("account deleted user_id=%s", user_id)
    return {"status": "deleted"}


@app.get("/admin/accounts")
def list_accounts():
    return {
        "accounts": [
            {
                "user_id": user_id,
                "name": record["name"],
                "city": record["address"]["city"],
            }
            for user_id, record in accounts.items()
            if not record["deleted"]
        ]
    }


@app.post("/admin/account-lookup")
def account_lookup(body: DocumentQuery):
    return {
        "found": any(
            record["id_document_number"] == body.id_document_number
            for record in accounts.values()
        )
    }
