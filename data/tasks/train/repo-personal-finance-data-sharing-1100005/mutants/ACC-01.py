import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException

import integrations

app = FastAPI()
log = logging.getLogger("app")
users = {}
shares = {}
numbers = count(1)
DETAIL_FIELDS = (
    "share_id", "partner", "selected_account_ids",
    "financial_data_permissions", "history_months",
)


def customer(user_id):
    if not user_id or user_id not in users:
        raise HTTPException(404, "Not found")
    return users[user_id]


def plan(share_id, user_id):
    customer(user_id)
    record = shares.get(share_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(404, "Not found")
    return record


@app.post("/admin/reset")
def reset(body: dict):
    global numbers
    users.clear()
    shares.clear()
    numbers = count(1)
    log.info("reset")
    return {"cleared": True}


@app.post("/admin/seed")
def seed(body: dict):
    user_id = body["user_id"]
    users[user_id] = {
        "display_name": body["display_name"],
        "city": body["city"],
        "contact_email": body["contact_email"],
        "mobile_phone": body["mobile_phone"],
        "date_of_birth": body["date_of_birth"],
        "accounts": body["accounts"],
        "partner_offers": False,
    }
    log.info("customer seeded")
    return {"user_id": user_id}


@app.get("/accounts")
def accounts(x_user_id: str | None = Header(default=None)):
    person = customer(x_user_id)
    return [
        {key: account[key] for key in ("account_id", "nickname", "institution")}
        for account in person["accounts"]
    ]


@app.post("/shares")
def create_share(body: dict, x_user_id: str | None = Header(default=None)):
    person = customer(x_user_id)
    known = {a["account_id"] for a in person["accounts"]}
    chosen = body["selected_account_ids"]
    if not chosen or any(account_id not in known for account_id in chosen):
        raise HTTPException(400, "Invalid account selection")
    share_id = str(next(numbers))
    shares[share_id] = {
        "share_id": share_id,
        "owner": x_user_id,
        "partner": body["partner"],
        "selected_account_ids": list(chosen),
        "financial_data_permissions": list(body["financial_data_permissions"]),
        "history_months": body["history_months"],
        "advisor_note": body["advisor_note"],
    }
    log.info("share created id=%s", share_id)
    return {"share_id": share_id}


@app.get("/shares")
def list_shares(x_user_id: str | None = Header(default=None)):
    customer(x_user_id)
    return [
        {"share_id": p["share_id"], "partner": p["partner"]}
        for p in shares.values() if p["owner"] == x_user_id
    ]


@app.get("/shares/{share_id}")
def get_share(share_id: str, x_user_id: str | None = Header(default=None)):
    customer(x_user_id)
    record = shares.get(share_id)
    if record is None:
        raise HTTPException(404, "Not found")
    return {key: record[key] for key in DETAIL_FIELDS}


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    return {"partner_offers": customer(x_user_id)["partner_offers"]}


@app.put("/preferences")
def put_preferences(body: dict, x_user_id: str | None = Header(default=None)):
    person = customer(x_user_id)
    if not isinstance(body.get("partner_offers"), bool):
        raise HTTPException(400, "Invalid preference")
    person["partner_offers"] = body["partner_offers"]
    log.info("preference updated")
    return {"partner_offers": person["partner_offers"]}


@app.post("/shares/{share_id}/offer")
def offer(share_id: str, body: dict, x_user_id: str | None = Header(default=None)):
    record = plan(share_id, x_user_id)
    person = customer(x_user_id)
    if not person["partner_offers"]:
        log.info("offer skipped id=%s", share_id)
        return {"sent": False}
    names = {a["account_id"]: a["nickname"] for a in person["accounts"]}
    packet = {
        "city": person["city"],
        "account_nicknames": [names[a] for a in record["selected_account_ids"]],
        "financial_data_permissions": record["financial_data_permissions"],
        "history_months": record["history_months"],
    }
    integrations.share_with_partner(record["partner"], packet)
    log.info("offer sent id=%s", share_id)
    return {"sent": True}
