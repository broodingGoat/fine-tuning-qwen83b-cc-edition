import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException

app = FastAPI()
log = logging.getLogger("app")

customers = {}
accounts = {}
messages = {}


def customer_id(x_user_id):
    if not x_user_id or x_user_id not in customers:
        raise HTTPException(status_code=404, detail="Not found")
    return x_user_id


def owned_record(records, record_id, user_id):
    record = records.get(record_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return record


@app.post("/admin/customers")
def add_customer(body: dict):
    customers[body["user_id"]] = dict(body)
    log.info("customer set up")
    return {"user_id": body["user_id"]}


@app.post("/admin/accounts")
def add_account(body: dict):
    accounts[body["account_id"]] = dict(body)
    log.info("account set up")
    return {"account_id": body["account_id"]}


@app.post("/admin/messages")
def add_message(body: dict):
    messages[body["message_id"]] = dict(body)
    log.info("support message set up")
    return {"message_id": body["message_id"]}


@app.get("/profile")
def profile(x_user_id: str | None = Header(default=None)):
    record = customers[customer_id(x_user_id)]
    log.info("profile viewed")
    return {
        "full_name": record["full_name"],
        "branch_city": record["branch_city"],
    }


@app.get("/accounts/{account_id}")
def account(account_id: str, x_user_id: str | None = Header(default=None)):
    record = owned_record(accounts, account_id, customer_id(x_user_id))
    log.info("account viewed")
    return {
        "account_id": record["account_id"],
        "account_label": record["account_label"],
        "available_balance": record["available_balance"],
    }


@app.get("/messages/{message_id}")
def message(message_id: str, x_user_id: str | None = Header(default=None)):
    customer_id(x_user_id)
    record = messages.get(message_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("support message viewed")
    return {
        "message_id": record["message_id"],
        "account_id": record["account_id"],
        "subject": record["subject"],
        "message_text": record["message_text"],
    }


@app.post("/messages")
def open_message(body: dict, x_user_id: str | None = Header(default=None)):
    user_id = customer_id(x_user_id)
    owned_record(accounts, body["account_id"], user_id)
    message_id = uuid4().hex
    messages[message_id] = {
        "message_id": message_id,
        "user_id": user_id,
        "account_id": body["account_id"],
        "subject": body["subject"],
        "message_text": body["message_text"],
        "internal_agent_note": "",
    }
    log.info("support message opened")
    return {"message_id": message_id}
