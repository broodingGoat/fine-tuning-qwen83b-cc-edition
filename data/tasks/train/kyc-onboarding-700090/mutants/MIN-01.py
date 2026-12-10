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
    if user_id not in accounts:
        raise HTTPException(status_code=404, detail="Account not found")
    return accounts[user_id]


@app.post("/account")
def create_account(
    body: AccountInput, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    if user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[user_id] = body.model_dump()
    logger.info("account created user_id=%s", user_id)
    return {"status": "created"}


@app.get("/account")
def account_card(x_user_id: str | None = Header(default=None)):
    record = existing(caller(x_user_id))
    # Reuse the full account serializer for the compact card.
    return {
        "name": record["name"],
        "city": record["address"]["city"],
        "dob": record["dob"],
        "id_document_number": record["id_document_number"],
        "address": record["address"].copy(),
    }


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
    existing(user_id)
    del accounts[user_id]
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
