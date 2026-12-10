from dataclasses import asdict, dataclass
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
import integrations


app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class StoredProfile:
    profile_id: int
    name: str
    age: int
    location: str
    orientation: str
    contact_email: str
    marketing_opt_in: bool


class Registration(BaseModel):
    name: str
    age: int
    location: str
    orientation: str
    contact_email: str
    marketing_opt_in: bool = False


class Revision(BaseModel):
    name: str | None = None
    age: int | None = None
    location: str | None = None
    orientation: str | None = None
    contact_email: str | None = None
    marketing_opt_in: bool | None = None


class Mailing(BaseModel):
    subject: str
    body: str


class Memory:
    def __init__(self):
        self.members = {}
        self.history = []
        self.counter = 0

    def note(self, kind, number):
        self.history.append((kind, number))
        logger.info("event=%s profile_id=%s", kind, number)

    def find(self, owner):
        try:
            return self.members[owner]
        except KeyError:
            raise HTTPException(404, "Profile not found")


store = Memory()


@app.post("/profiles")
def register(payload: Registration, x_user_id: str = Header(...)):
    if x_user_id in store.members:
        raise HTTPException(409, "Profile already exists")
    store.counter += 1
    item = StoredProfile(profile_id=store.counter, **payload.model_dump())
    store.members[x_user_id] = item
    store.note("profile_created", item.profile_id)
    return asdict(item)


@app.get("/profiles/me")
def mine(x_user_id: str = Header(...)):
    return asdict(store.find(x_user_id))


@app.patch("/profiles/me")
def revise(payload: Revision, x_user_id: str = Header(...)):
    item = store.find(x_user_id)
    updates = payload.model_dump(exclude_unset=True)
    changed_preference = (
        "marketing_opt_in" in updates
        and updates["marketing_opt_in"] != item.marketing_opt_in
    )
    for key, value in updates.items():
        setattr(item, key, value)
    store.note("profile_updated", item.profile_id)
    if changed_preference:
        store.note("marketing_preference_updated", item.profile_id)
    return asdict(item)


@app.delete("/profiles/me")
def remove(x_user_id: str = Header(...)):
    item = store.find(x_user_id)
    store.members.pop(x_user_id)
    store.note("profile_deleted", item.profile_id)
    return {"deleted": True}


@app.get("/admin/profiles")
def directory():
    return {"profiles": [asdict(item) for item in store.members.values()]}


@app.post("/admin/campaigns/send")
def campaign(payload: Mailing):
    recipients = [
        item for item in store.members.values() if item.marketing_opt_in
    ]
    for item in recipients:
        integrations.send_email(item.contact_email, payload.subject, payload.body)
        store.note("campaign_sent", item.profile_id)
    logger.info("campaign_completed sent=%s", len(recipients))
    return {"sent": len(recipients)}


@app.get("/admin/audit")
def history():
    return {
        "events": [
            {"event": kind, "profile_id": number}
            for kind, number in store.history
        ]
    }
