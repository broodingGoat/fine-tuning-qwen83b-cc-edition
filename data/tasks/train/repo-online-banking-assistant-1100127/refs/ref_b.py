import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
store = {"customers": {}, "accounts": {}, "messages": {}}


class CustomerInput(BaseModel):
    user_id: str
    full_name: str
    email: str
    mobile_phone: str
    birth_date: str
    mailing_address: str
    branch_city: str


class AccountInput(BaseModel):
    account_id: str
    user_id: str
    account_label: str
    available_balance: float
    routing_number: str
    statement_delivery_address: str


class MessageInput(BaseModel):
    message_id: str
    user_id: str
    account_id: str
    subject: str
    message_text: str
    internal_agent_note: str


class NewMessage(BaseModel):
    account_id: str
    subject: str
    message_text: str


def current_user(header_value):
    if header_value is None or header_value not in store["customers"]:
        raise HTTPException(404, "Not found")
    return header_value


def customer_record(collection, key, header_value):
    user_id = current_user(header_value)
    row = store[collection].get(key)
    if row is None or row["user_id"] != user_id:
        raise HTTPException(404, "Not found")
    return row


@app.post("/admin/customers")
def create_customer(data: CustomerInput):
    row = data.model_dump()
    store["customers"][row["user_id"]] = row
    logger.info("customer created")
    return {"user_id": row["user_id"]}


@app.post("/admin/accounts")
def create_account(data: AccountInput):
    row = data.model_dump()
    store["accounts"][row["account_id"]] = row
    logger.info("account created")
    return {"account_id": row["account_id"]}


@app.post("/admin/messages")
def create_existing_message(data: MessageInput):
    row = data.model_dump()
    store["messages"][row["message_id"]] = row
    logger.info("conversation created")
    return {"message_id": row["message_id"]}


@app.get("/profile")
def get_profile(x_user_id: str | None = Header(None)):
    row = store["customers"][current_user(x_user_id)]
    logger.info("profile read")
    return {key: row[key] for key in ("full_name", "branch_city")}


@app.get("/accounts/{account_id}")
def get_account(account_id: str, x_user_id: str | None = Header(None)):
    row = customer_record("accounts", account_id, x_user_id)
    logger.info("balance read")
    return {
        key: row[key]
        for key in ("account_id", "account_label", "available_balance")
    }


@app.get("/messages/{message_id}")
def get_message(message_id: str, x_user_id: str | None = Header(None)):
    row = customer_record("messages", message_id, x_user_id)
    logger.info("conversation read")
    return {
        key: row[key]
        for key in ("message_id", "account_id", "subject", "message_text")
    }


@app.post("/messages")
def start_message(data: NewMessage, x_user_id: str | None = Header(None)):
    user_id = current_user(x_user_id)
    account = store["accounts"].get(data.account_id)
    if account is None or account["user_id"] != user_id:
        raise HTTPException(404, "Not found")
    identifier = uuid4().hex
    store["messages"][identifier] = {
        "message_id": identifier,
        "user_id": user_id,
        "account_id": data.account_id,
        "subject": data.subject,
        "message_text": data.message_text,
        "internal_agent_note": "",
    }
    logger.info("conversation started")
    return {"message_id": identifier}
