import logging

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")
accounts = {}


def owned_account(account_id, user_id):
    record = accounts.get(account_id)
    if record is None or not user_id or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Account not found")
    return record


@app.post("/admin/reset")
def reset():
    accounts.clear()
    logger.info("account import reset")
    return {"ok": True}


@app.post("/admin/accounts")
def import_account(record: dict = Body(...)):
    accounts[record["account_id"]] = record
    logger.info("account imported")
    return {"account_id": record["account_id"]}


@app.get("/accounts/{account_id}")
def overview(account_id: str, x_user_id: str | None = Header(default=None)):
    record = owned_account(account_id, x_user_id)
    logger.info("account overview opened")
    return {
        "account_id": record["account_id"],
        "available_balance": record["available_balance"],
    }


@app.get("/accounts/{account_id}/transactions")
def transactions(account_id: str, x_user_id: str | None = Header(default=None)):
    record = accounts.get(account_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Account not found")
    logger.info("transaction history opened")
    return {"account_id": account_id, "transactions": record["transactions"]}


@app.get("/accounts/{account_id}/delegates")
def delegates(account_id: str, x_user_id: str | None = Header(default=None)):
    record = owned_account(account_id, x_user_id)
    logger.info("delegate list opened")
    return {"account_id": account_id, "delegates": record["delegates"]}


@app.patch("/accounts/{account_id}/delegates/{delegate_id}")
def change_delegate(
    account_id: str,
    delegate_id: str,
    change: dict = Body(...),
    x_user_id: str | None = Header(default=None),
):
    record = owned_account(account_id, x_user_id)
    for delegate in record["delegates"]:
        if delegate["delegate_id"] == delegate_id:
            delegate["relationship_note"] = change["relationship_note"]
            logger.info("delegate relationship updated")
            return {
                "delegate_id": delegate_id,
                "relationship_note": delegate["relationship_note"],
            }
    raise HTTPException(status_code=404, detail="Delegate not found")
