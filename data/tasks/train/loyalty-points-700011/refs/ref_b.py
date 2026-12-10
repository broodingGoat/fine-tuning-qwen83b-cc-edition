import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


logger = logging.getLogger("app")
app = FastAPI()


class NewMember(BaseModel):
    member_id: str
    name: str
    email: str


class NewPurchase(BaseModel):
    purchase_id: str
    member_id: str
    item: str
    total: float


@dataclass
class Member:
    member_id: str
    name: str
    email: str
    purchases: list = field(default_factory=list)
    deliveries: list = field(default_factory=list)

    def purchase_rows(self):
        return [purchase.copy() for purchase in self.purchases]

    def export_row(self):
        return {
            "member_id": self.member_id,
            "name": self.name,
            "email": self.email,
            "purchases": self.purchase_rows(),
        }

    def account_row(self):
        return {
            **self.export_row(),
            "deliveries": [delivery.copy() for delivery in self.deliveries],
        }


class Store:
    def __init__(self):
        self.members = {}
        self.purchase_ids = set()

    def find(self, member_id):
        result = self.members.get(member_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Member not found")
        return result


store = Store()


@app.post("/admin/members")
def register(payload: NewMember):
    if payload.member_id in store.members:
        raise HTTPException(status_code=409, detail="Member already exists")
    store.members[payload.member_id] = Member(
        payload.member_id, payload.name, payload.email
    )
    logger.info("registered loyalty member")
    return {"member_id": payload.member_id}


@app.post("/admin/purchases")
def record_sale(payload: NewPurchase):
    member = store.find(payload.member_id)
    if payload.purchase_id in store.purchase_ids:
        raise HTTPException(status_code=409, detail="Purchase already exists")

    receipt = {
        "purchase_id": payload.purchase_id,
        "item": payload.item,
        "total": payload.total,
    }
    member.purchases.append(receipt)
    store.purchase_ids.add(payload.purchase_id)

    integrations.send_email(
        to=member.email,
        subject="Purchase receipt",
        body=f"Receipt for {payload.item}: {payload.total}",
    )
    member.deliveries.append(
        {
            "service": "email",
            "purpose": "purchase_receipt",
            "fields_sent": ["email", "item", "total"],
        }
    )
    logger.info("sale recorded")
    return {"purchase_id": payload.purchase_id}


@app.get("/admin/bulk-export")
def export_members():
    logger.info("staff export generated")
    return {"members": [member.export_row() for member in store.members.values()]}


@app.get("/account/data")
def my_account(x_user_id: str | None = Header(default=None)):
    member = store.find(x_user_id)
    logger.info("account overview requested")
    return member.account_row()
