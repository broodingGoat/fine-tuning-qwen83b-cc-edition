import logging
from dataclasses import dataclass, field
from itertools import count

from fastapi import APIRouter, FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email, track


log = logging.getLogger("app")
app = FastAPI()
router = APIRouter()
sequence = count(1)


class Enrollment(BaseModel):
    name: str
    email: str


class BasketPurchase(BaseModel):
    item_name: str
    amount_cents: int


@dataclass
class Member:
    account_id: str
    name: str
    email: str
    history: list = field(default_factory=list)
    destinations: set = field(default_factory=set)

    def summary(self):
        return {
            "account_id": self.account_id,
            "name": self.name,
            "email": self.email,
        }


members = {}


def member_for(identifier: str) -> Member:
    try:
        return members[identifier]
    except KeyError:
        raise HTTPException(404, "Account not found")


@router.post("/account")
def join(payload: Enrollment, x_user_id: str = Header(...)):
    if x_user_id in members:
        raise HTTPException(409, "Account already exists")
    member = Member(x_user_id, payload.name, payload.email)
    members[x_user_id] = member
    log.info("enrollment completed")
    return member.summary()


@router.get("/account")
def view(x_user_id: str = Header(...)):
    return member_for(x_user_id).summary()


@router.post("/purchases")
def record_purchase(payload: BasketPurchase, x_user_id: str = Header(...)):
    member = member_for(x_user_id)
    row = {
        "purchase_id": next(sequence),
        "item_name": payload.item_name,
        "amount_cents": payload.amount_cents,
    }
    member.history.append(row)
    send_email(
        to=member.email,
        subject="Store receipt",
        body=f"Receipt for {row['item_name']}: {row['amount_cents']} cents",
    )
    member.destinations.add("email")
    track(
        event="purchase_recorded",
        properties={
            "account_id": member.account_id,
            "purchase_id": row["purchase_id"],
        },
    )
    member.destinations.add("analytics")
    log.info("purchase completed")
    return row.copy()


@router.get("/account/data")
def activity(x_user_id: str = Header(...)):
    member = member_for(x_user_id)
    return {
        "account": member.summary(),
        "purchases": [entry.copy() for entry in member.history],
        "services": sorted(member.destinations),
    }


@router.delete("/account")
def leave(x_user_id: str = Header(...)):
    member_for(x_user_id)
    members.pop(x_user_id)
    log.info("membership ended")
    return {"deleted": True}


@router.get("/admin/export")
def export():
    return {
        "accounts": [member.summary() for member in members.values()],
        "purchases": [
            {"account_id": member.account_id, **purchase}
            for member in members.values()
            for purchase in member.history
        ],
    }


app.include_router(router)
