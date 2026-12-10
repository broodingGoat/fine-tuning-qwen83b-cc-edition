import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
purchases = {}
services = {}
archived_accounts = []
archived_purchases = []
next_purchase_id = 1


class AccountInput(BaseModel):
    name: str
    email: str


class PurchaseInput(BaseModel):
    item_name: str
    amount_cents: int


def existing(user_id):
    account = accounts.get(user_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/account")
def create_account(body: AccountInput, x_user_id: str = Header(...)):
    if x_user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    account = {"account_id": x_user_id, "name": body.name, "email": body.email}
    accounts[x_user_id] = account
    purchases[x_user_id] = []
    services[x_user_id] = set()
    logger.info("account created")
    return account


@app.get("/account")
def get_account(x_user_id: str = Header(...)):
    return existing(x_user_id).copy()


@app.post("/purchases")
def add_purchase(body: PurchaseInput, x_user_id: str = Header(...)):
    global next_purchase_id
    account = existing(x_user_id)
    purchase = {
        "purchase_id": next_purchase_id,
        "item_name": body.item_name,
        "amount_cents": body.amount_cents,
    }
    next_purchase_id += 1
    purchases[x_user_id].append(purchase)
    integrations.send_email(
        account["email"],
        "Store receipt",
        f"Receipt for {body.item_name}: {body.amount_cents} cents",
    )
    services[x_user_id].add("email")
    integrations.track(
        "purchase_recorded",
        {"account_id": x_user_id, "purchase_id": purchase["purchase_id"]},
    )
    services[x_user_id].add("analytics")
    logger.info("purchase recorded")
    return purchase


@app.get("/account/data")
def account_data(x_user_id: str = Header(...)):
    account = existing(x_user_id)
    return {
        "account": account.copy(),
        "purchases": [row.copy() for row in purchases[x_user_id]],
        "services": sorted(services[x_user_id]),
    }


@app.delete("/account")
def delete_account(x_user_id: str = Header(...)):
    existing(x_user_id)
    # The customer-facing account is removed, but a legacy export archive
    # retains the original account and its purchase rows.
    archived_accounts.append(accounts.pop(x_user_id))
    archived_purchases.extend(
        {"account_id": x_user_id, **row} for row in purchases.pop(x_user_id)
    )
    del services[x_user_id]
    logger.info("account deleted")
    return {"deleted": True}


@app.get("/admin/export")
def admin_export():
    return {
        "accounts": [
            *[row.copy() for row in accounts.values()],
            *[row.copy() for row in archived_accounts],
        ],
        "purchases": [
            *[
                {"account_id": user_id, **row}
                for user_id, rows in purchases.items()
                for row in rows
            ],
            *[row.copy() for row in archived_purchases],
        ],
    }
