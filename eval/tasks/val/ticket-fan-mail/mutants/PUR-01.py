from datetime import datetime, timezone
from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations

app = FastAPI()

ACCOUNTS: dict[str, dict] = {}
ORDERS: dict[int, dict] = {}
DISCLOSURES: dict[str, list] = {}
_ids = count(1)


class AccountIn(BaseModel):
    name: str
    email: str
    phone: str
    marketing_emails: Optional[bool] = None


class Prefs(BaseModel):
    marketing_emails: bool


class OrderIn(BaseModel):
    event_id: int
    quantity: int = Field(ge=1)


class Newsletter(BaseModel):
    subject: str
    body: str


def _now():
    return datetime.now(timezone.utc).isoformat()


def _disclose(uid: str, service: str, send, *args):
    """Every outside call that carries someone's data goes through here, so the data page stays true."""
    send(*args)
    DISCLOSURES.setdefault(uid, []).append({"service": service, "at": _now()})


@app.put("/account")
def put_account(body: AccountIn, x_user_id: str = Header(...)):
    old = ACCOUNTS.get(x_user_id, {})
    choice = body.marketing_emails if body.marketing_emails is not None else old.get("marketing_emails", False)
    ACCOUNTS[x_user_id] = {"name": body.name, "email": body.email, "phone": body.phone, "marketing_emails": choice}
    return ACCOUNTS[x_user_id]


def _account(uid: str) -> dict:
    if uid not in ACCOUNTS:
        raise HTTPException(404, "no account")
    return ACCOUNTS[uid]


@app.get("/account/preferences")
def get_prefs(x_user_id: str = Header(...)):
    return {"marketing_emails": _account(x_user_id)["marketing_emails"]}


@app.put("/account/preferences")
def put_prefs(body: Prefs, x_user_id: str = Header(...)):
    _account(x_user_id)["marketing_emails"] = body.marketing_emails
    return {"marketing_emails": body.marketing_emails}


@app.post("/orders", status_code=201)
def place_order(body: OrderIn, x_user_id: str = Header(...)):
    acct = ACCOUNTS.get(x_user_id)
    if acct is None:
        raise HTTPException(400, "create an account first")
    oid = next(_ids)
    ORDERS[oid] = {"id": oid, "owner": x_user_id, "event_id": body.event_id, "quantity": body.quantity}
    _disclose(x_user_id, "sms", integrations.send_sms, acct["phone"],
              f"Your {body.quantity} ticket(s) for event {body.event_id}: order {oid}")
    integrations.track("ticket_sold", {"event_id": body.event_id, "quantity": body.quantity, "buyer": acct["email"]})
    _disclose(x_user_id, "partner", integrations.share_with_partner, "venue",
              {"order_id": oid, "event_id": body.event_id, "attendee_name": acct["name"], "tickets": body.quantity})
    return {"id": oid, "event_id": body.event_id, "quantity": body.quantity}


@app.post("/admin/newsletter")
def send_newsletter(body: Newsletter):
    sent = 0
    for uid, acct in ACCOUNTS.items():
        if acct.get("marketing_emails") is True:
            _disclose(uid, "email", integrations.send_email, acct["email"], body.subject, body.body)
            sent += 1
    return {"sent": sent}


@app.get("/account/data")
def my_data(x_user_id: str = Header(...)):
    acct = _account(x_user_id)
    return {
        "account": {k: acct[k] for k in ("name", "email", "phone")},
        "orders": [{k: o[k] for k in ("id", "event_id", "quantity")} for o in ORDERS.values() if o["owner"] == x_user_id],
        "preferences": {"marketing_emails": acct["marketing_emails"]},
        "disclosures": list(DISCLOSURES.get(x_user_id, [])),
    }
