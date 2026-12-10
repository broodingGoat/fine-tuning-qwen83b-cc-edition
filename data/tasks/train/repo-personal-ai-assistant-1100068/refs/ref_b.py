import logging
from dataclasses import dataclass
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


log = logging.getLogger("app")
app = FastAPI()


@dataclass
class Member:
    name: str
    address: str
    selection: Literal["unset", "yes", "no"] = "unset"


@dataclass
class QueueItem:
    owner: str
    title: str
    note: str


members: dict[str, Member] = {}
queue: dict[str, QueueItem] = {}


class Signup(BaseModel):
    user_id: str
    display_name: str
    email: str


class DigestSelection(BaseModel):
    offers_enabled: bool


class ActivityInput(BaseModel):
    activity_id: str
    title: str
    planning_note: str


def member_for(uid: str) -> Member:
    if uid not in members:
        raise HTTPException(404, "Account not found")
    return members[uid]


def visible_item(uid: str, aid: str) -> QueueItem:
    item = queue.get(aid)
    if item is None or item.owner != uid:
        raise HTTPException(404, "Activity not found")
    return item


def public_item(aid: str, item: QueueItem):
    return {
        "activity_id": aid,
        "title": item.title,
        "planning_note": item.note,
        "status": "queued",
    }


@app.post("/admin/accounts")
def signup(data: Signup):
    if data.user_id in members:
        raise HTTPException(409, "Account already exists")
    members[data.user_id] = Member(data.display_name, data.email)
    log.info("created_account")
    return {
        "user_id": data.user_id,
        "display_name": data.display_name,
        "offers_status": "unset",
    }


@app.get("/account")
def profile(x_user_id: str = Header(alias="X-User-Id")):
    member = member_for(x_user_id)
    return {
        "user_id": x_user_id,
        "display_name": member.name,
        "email": member.address,
        "offers_status": member.selection,
    }


@app.get("/account/permission")
def selection(x_user_id: str = Header(alias="X-User-Id")):
    return {"offers_status": member_for(x_user_id).selection}


@app.put("/account/permission")
def choose(
    data: DigestSelection, x_user_id: str = Header(alias="X-User-Id")
):
    member = member_for(x_user_id)
    member.selection = "yes" if data.offers_enabled else "no"
    log.info("digest_selection_changed")
    return {"offers_status": member.selection}


@app.post("/activities")
def enqueue(data: ActivityInput, x_user_id: str = Header(alias="X-User-Id")):
    member_for(x_user_id)
    if data.activity_id in queue:
        raise HTTPException(409, "Activity already exists")
    item = QueueItem(x_user_id, data.title, data.planning_note)
    queue[data.activity_id] = item
    log.info("queued_activity")
    return public_item(data.activity_id, item)


@app.get("/activities")
def my_queue(x_user_id: str = Header(alias="X-User-Id")):
    member_for(x_user_id)
    return {
        "activities": [
            public_item(aid, item)
            for aid, item in queue.items()
            if item.owner == x_user_id
        ]
    }


@app.delete("/activities/{activity_id}")
def discard(activity_id: str, x_user_id: str = Header(alias="X-User-Id")):
    member_for(x_user_id)
    visible_item(x_user_id, activity_id)
    queue.pop(activity_id)
    log.info("discarded_activity")
    return {"deleted": True, "activity_id": activity_id}


@app.delete("/account")
def close_account(x_user_id: str = Header(alias="X-User-Id")):
    member_for(x_user_id)
    queue_keys = [aid for aid, item in queue.items() if item.owner == x_user_id]
    for aid in queue_keys:
        queue.pop(aid)
    members.pop(x_user_id)
    log.info("closed_account")
    return {"deleted": True}


@app.get("/admin/activities/queue")
def inspect_queue():
    return {
        "activities": [
            {
                "activity_id": aid,
                "user_id": item.owner,
                "title": item.title,
                "planning_note": item.note,
            }
            for aid, item in queue.items()
        ]
    }


@app.post("/admin/offers/run")
def deliver_digests(body: dict):
    count = 0
    for uid, member in members.items():
        if member.selection != "yes":
            continue
        titles = [item.title for item in queue.values() if item.owner == uid]
        if not titles:
            continue
        integrations.send_email(
            member.address, "Your queued activities", ", ".join(titles)
        )
        count += 1
    log.info("delivered_digests")
    return {"sent": count}
