import logging

from fastapi import FastAPI, Header, HTTPException


app = FastAPI()
events = logging.getLogger("app")
ledger = {}

OVERVIEW = ("account_id", "display_name", "city", "balance_cents")
LIST_ENTRY = ("transaction_id", "posted_at", "amount_cents", "description")


def select(source, fields):
    return {field: source[field] for field in fields}


def find(account_id):
    record = ledger.get(account_id)
    if record is None:
        raise HTTPException(404, "Account not found")
    return record


def customer_record(account_id, caller):
    record = ledger.get(account_id)
    if record is None or record["customer_id"] != caller:
        raise HTTPException(404, "Account not found")
    return record


@app.post("/admin/accounts")
async def add_account(payload: dict):
    key = payload["account_id"]
    if key in ledger:
        raise HTTPException(409, "Account already exists")
    ledger[key] = {
        "details": dict(payload),
        "customer_id": payload["customer_id"],
        "balance": payload["balance_cents"],
        "entries": [],
    }
    events.info("account_created")
    return {"account_id": key}


@app.post("/admin/accounts/{account_id}/transactions")
async def add_entry(account_id: str, payload: dict):
    record = find(account_id)
    if any(
        entry["transaction_id"] == payload["transaction_id"]
        for entry in record["entries"]
    ):
        raise HTTPException(409, "Transaction already exists")
    record["entries"].append(dict(payload))
    record["balance"] += payload["amount_cents"]
    events.info("transaction_posted")
    return {
        "transaction_id": payload["transaction_id"],
        "balance_cents": record["balance"],
    }


@app.get("/accounts/{account_id}/summary")
async def get_overview(
    account_id: str, caller: str = Header(alias="X-User-Id")
):
    record = customer_record(account_id, caller)
    overview = select(record["details"], OVERVIEW)
    overview["balance_cents"] = record["balance"]
    events.info("account_summary_viewed")
    return overview


@app.get("/accounts/{account_id}/transactions")
async def get_entries(
    account_id: str, caller: str = Header(alias="X-User-Id")
):
    record = customer_record(account_id, caller)
    result = [select(entry, LIST_ENTRY) for entry in record["entries"]]
    events.info("transaction_history_viewed")
    return {"transactions": result}
