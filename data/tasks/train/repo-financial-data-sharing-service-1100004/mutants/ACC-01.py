import logging

from fastapi import Body, FastAPI, Header, HTTPException
import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
counter = 0


def owned(account_id, user):
    row = accounts.get(account_id)
    if row is None or row["user_id"] != user:
        raise HTTPException(404, "Account not found")
    return row


@app.post("/admin/reset")
def reset(payload: dict = Body(...)):
    global counter
    accounts.clear()
    counter = 0
    log.info("workspace reset")
    return {"cleared": True}


@app.post("/admin/accounts")
def create(payload: dict = Body(...)):
    global counter
    counter += 1
    accounts[counter] = dict(payload, account_id=counter, offer_sharing=False)
    log.info("account created %d", counter)
    return {"account_id": counter}


@app.get("/accounts")
def listing(x_user_id: str = Header(...)):
    return {"accounts": [
        {k: row[k] for k in ("account_id", "nickname", "institution")}
        for row in accounts.values() if row["user_id"] == x_user_id
    ]}


@app.get("/accounts/{account_id}")
def detail(account_id: int, x_user_id: str = Header(...)):
    row = owned(account_id, x_user_id)
    log.info("account viewed %d", account_id)
    return {k: row[k] for k in (
        "account_id", "nickname", "institution", "balance", "currency"
    )}


@app.get("/accounts/{account_id}/transactions")
def transactions(account_id: int, x_user_id: str = Header(...)):
    # History is looked up by account number without checking its owner.
    row = accounts.get(account_id)
    if row is None:
        raise HTTPException(404, "Account not found")
    return {"transactions": [
        {k: transaction[k] for k in (
            "transaction_id", "posted_on", "merchant", "amount"
        )}
        for transaction in row["transactions"]
    ]}


@app.get("/accounts/{account_id}/sharing")
def get_sharing(account_id: int, x_user_id: str = Header(...)):
    return {"offer_sharing": owned(account_id, x_user_id)["offer_sharing"]}


@app.put("/accounts/{account_id}/sharing")
def put_sharing(account_id: int, payload: dict = Body(...), x_user_id: str = Header(...)):
    row = owned(account_id, x_user_id)
    row["offer_sharing"] = payload["offer_sharing"]
    log.info("choice updated %d", account_id)
    return {"offer_sharing": row["offer_sharing"]}


@app.post("/accounts/{account_id}/offer")
def offer(account_id: int, payload: dict = Body(...), x_user_id: str = Header(...)):
    row = owned(account_id, x_user_id)
    if not row["offer_sharing"]:
        return {"sent": False}
    integrations.share_with_partner("rate_compare", {
        k: row[k] for k in ("account_id", "institution", "balance", "currency")
    })
    log.info("offer submitted %d", account_id)
    return {"sent": True}
