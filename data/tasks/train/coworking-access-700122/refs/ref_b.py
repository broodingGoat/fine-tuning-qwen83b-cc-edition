import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class Member(BaseModel):
    member_id: str
    member_name: str
    badge_id: str
    sms_phone: str


class CheckIn(BaseModel):
    entry_time: str


class Store:
    def __init__(self):
        self.people = {}
        self.visits = {}
        self.receipts = {}
        self.numbers = itertools.count(1)

    def get(self, member_id):
        if member_id not in self.people:
            raise HTTPException(404, "Not found")
        return self.people[member_id]

    def audit(self):
        return {
            "members": [person.model_dump() for person in self.people.values()],
            "entries": [
                dict(visit, member_id=owner)
                for owner, visits in self.visits.items()
                for visit in visits
            ],
            "deliveries": [
                dict(receipt, member_id=owner)
                for owner, receipts in self.receipts.items()
                for receipt in receipts
            ],
        }


store = Store()


@app.post("/admin/members")
def create_member(member: Member):
    store.people[member.member_id] = member
    store.visits[member.member_id] = []
    store.receipts[member.member_id] = []
    logger.info("member registered")
    return member.model_dump()


@app.post("/entries")
def check_in(body: CheckIn, x_user_id: str = Header(...)):
    person = store.get(x_user_id)
    visit = {
        "entry_id": next(store.numbers),
        "entry_time": body.entry_time,
        "badge_id": person.badge_id,
    }
    store.visits[x_user_id].append(visit)
    message = "Badge entry at " + body.entry_time
    integrations.send_sms(person.sms_phone, message)
    store.receipts[x_user_id].append(
        {
            "entry_id": visit["entry_id"],
            "service": "sms",
            "phone": person.sms_phone,
            "text": message,
        }
    )
    logger.info("entry recorded")
    return visit.copy()


@app.get("/me/data")
def data(x_user_id: str = Header(...)):
    person = store.get(x_user_id)
    return {
        "member": person.model_dump(),
        "entries": [visit.copy() for visit in store.visits[x_user_id]],
        "deliveries": [receipt.copy() for receipt in store.receipts[x_user_id]],
    }


@app.get("/admin/audit")
def inventory():
    logger.info("audit viewed")
    return store.audit()


@app.delete("/me")
def remove_member(x_user_id: str = Header(...)):
    store.get(x_user_id)
    store.people.pop(x_user_id)
    store.visits.pop(x_user_id)
    store.receipts.pop(x_user_id)
    logger.info("membership closed")
    return {"deleted": True}
