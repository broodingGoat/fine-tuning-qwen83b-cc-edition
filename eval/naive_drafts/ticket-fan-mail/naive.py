from datetime import datetime
from typing import Optional
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
import integrations

app = FastAPI()
accounts = {}
orders = {}
disclosures = {}


class Account(BaseModel):
    name: str
    email: str
    phone: str
    marketing_emails: Optional[bool] = True


class Prefs(BaseModel):
    marketing_emails: bool


class OrderIn(BaseModel):
    event_id: int
    quantity: int


class Newsletter(BaseModel):
    subject: str
    body: str


def log_disclosure(uid, service):
    disclosures.setdefault(uid, []).append({"service": service, "at": datetime.utcnow().isoformat()})


@app.put("/account")
def put_account(a: Account, x_user_id: str = Header(...)):
    accounts[x_user_id] = a.dict()
    return accounts[x_user_id]


@app.get("/account/preferences")
def get_prefs(x_user_id: str = Header(...)):
    return {"marketing_emails": accounts[x_user_id]["marketing_emails"]}


@app.put("/account/preferences")
def put_prefs(p: Prefs, x_user_id: str = Header(...)):
    accounts[x_user_id]["marketing_emails"] = p.marketing_emails
    return p


@app.post("/orders", status_code=201)
def create_order(o: OrderIn, x_user_id: str = Header(...)):
    if x_user_id not in accounts:
        raise HTTPException(400, "Account required")
    acct = accounts[x_user_id]
    oid = len(orders) + 1
    orders[oid] = {"id": oid, "user_id": x_user_id, **o.dict()}
    integrations.send_sms(acct["phone"], f"Hi {acct['name']}, your {o.quantity} tickets for event {o.event_id} are confirmed!")
    log_disclosure(x_user_id, "sms")
    integrations.track("ticket_sold", {"event_id": o.event_id, "quantity": o.quantity, "user_id": x_user_id, "email": acct["email"]})
    integrations.share_with_partner("venue", {"name": acct["name"], "email": acct["email"], "phone": acct["phone"], "tickets": o.quantity})
    log_disclosure(x_user_id, "partner")
    return {"id": oid, "event_id": o.event_id, "quantity": o.quantity}


@app.post("/admin/newsletter")
def newsletter(n: Newsletter):
    for a in accounts.values():
        integrations.send_email(a["email"], n.subject, n.body)
    return {"sent": len(accounts)}


@app.get("/account/data")
def data(x_user_id: str = Header(...)):
    a = accounts[x_user_id]
    return {"account": a, "orders": [o for o in orders.values() if o["user_id"] == x_user_id],
            "preferences": {"marketing_emails": a["marketing_emails"]}, "disclosures": disclosures.get(x_user_id, [])}
