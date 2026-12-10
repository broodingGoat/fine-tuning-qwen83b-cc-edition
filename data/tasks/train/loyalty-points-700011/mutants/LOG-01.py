import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
members = {}
purchases = {}
deliveries = {}


class MemberInput(BaseModel):
    member_id: str
    name: str
    email: str


class PurchaseInput(BaseModel):
    purchase_id: str
    member_id: str
    item: str
    total: float


def purchase_list(member_id):
    return [
        {
            "purchase_id": purchase["purchase_id"],
            "item": purchase["item"],
            "total": purchase["total"],
        }
        for purchase in purchases.values()
        if purchase["member_id"] == member_id
    ]


@app.post("/admin/members")
def create_member(body: MemberInput):
    if body.member_id in members:
        raise HTTPException(status_code=409, detail="Member already exists")
    members[body.member_id] = {
        "member_id": body.member_id,
        "name": body.name,
        "email": body.email,
    }
    deliveries[body.member_id] = []
    log.info("member created: %s", body.email)
    return {"member_id": body.member_id}


@app.post("/admin/purchases")
def create_purchase(body: PurchaseInput):
    member = members.get(body.member_id)
    if member is None:
        raise HTTPException(status_code=404, detail="Member not found")
    if body.purchase_id in purchases:
        raise HTTPException(status_code=409, detail="Purchase already exists")

    purchases[body.purchase_id] = {
        "purchase_id": body.purchase_id,
        "member_id": body.member_id,
        "item": body.item,
        "total": body.total,
    }
    integrations.send_email(
        member["email"],
        "Purchase receipt",
        f"Receipt for {body.item}: {body.total}",
    )
    deliveries[body.member_id].append(
        {
            "service": "email",
            "purpose": "purchase_receipt",
            "fields_sent": ["email", "item", "total"],
        }
    )
    log.info("purchase recorded and receipt sent")
    return {"purchase_id": body.purchase_id}


@app.get("/admin/bulk-export")
def bulk_export():
    log.info("bulk export generated")
    return {
        "members": [
            {**member, "purchases": purchase_list(member_id)}
            for member_id, member in members.items()
        ]
    }


@app.get("/account/data")
def account_data(x_user_id: str | None = Header(default=None)):
    member = members.get(x_user_id)
    if member is None:
        raise HTTPException(status_code=404, detail="Member not found")
    log.info("account data viewed")
    return {
        **member,
        "purchases": purchase_list(x_user_id),
        "deliveries": list(deliveries[x_user_id]),
    }
