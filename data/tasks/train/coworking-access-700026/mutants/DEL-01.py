import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
app.state.members = {}
app.state.deleted_members = set()
log = logging.getLogger("app")


class Member(BaseModel):
    member_id: str
    member_name: str
    badge_id: str
    member_email: str
    badge_help_phone: str
    entry_times: list[str]


class Entry(BaseModel):
    entry_time: str


def find_member(member_id: str) -> dict:
    member = app.state.members.get(member_id)
    if member is None or member_id in app.state.deleted_members:
        raise HTTPException(status_code=404, detail="Member not found")
    return member


@app.post("/admin/members")
def create_member(member: Member):
    app.state.members[member.member_id] = member.model_dump()
    app.state.deleted_members.discard(member.member_id)
    log.info("member created")
    return {"member_id": member.member_id}


@app.post("/admin/members/{member_id}/entries")
def add_entry(member_id: str, entry: Entry):
    member = find_member(member_id)
    member["entry_times"].append(entry.entry_time)
    log.info("entry added")
    return {"member_id": member_id, "entry_times": list(member["entry_times"])}


@app.get("/members/me")
def my_member(x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Identity required")
    return dict(find_member(x_user_id))


@app.get("/admin/members/export")
def export_members():
    rows = [dict(app.state.members[key]) for key in sorted(app.state.members)]
    for row in rows:
        row["entry_times"] = list(row["entry_times"])
    integrations.track("badge_bulk_export", {"count": len(rows)})
    log.info("bulk export completed")
    return {"count": len(rows), "members": rows}


@app.delete("/admin/members/{member_id}")
def delete_member(member_id: str):
    find_member(member_id)
    app.state.deleted_members.add(member_id)
    log.info("member deleted")
    return {"deleted": True, "member_id": member_id}
