import logging
from datetime import datetime
from enum import Enum
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("app")
app = FastAPI()
members = {}
checkins = []
total_visits = 0


class Plan(str, Enum):
    basic = "basic"
    premium = "premium"


class Member(BaseModel):
    full_name: str
    email: str
    phone: str
    date_of_birth: str
    plan: Plan
    medical_notes: str


class Checkin(BaseModel):
    member_id: int


@app.post("/members", status_code=201)
def register(m: Member):
    mid = len(members) + 1
    while mid in members:
        mid += 1
    members[mid] = {"id": mid, **m.dict(), "plan": m.plan.value}
    logger.info(f"Registered member {mid}: {m.full_name} ({m.email}, {m.phone})")
    return {"id": mid, "full_name": m.full_name, "plan": m.plan.value}


@app.get("/members/search")
def search(q: str):
    return [m for m in members.values() if q.lower() in m["full_name"].lower()]


@app.post("/checkins", status_code=201)
def checkin(c: Checkin):
    global total_visits
    if c.member_id not in members:
        raise HTTPException(404, "Member not found")
    m = members[c.member_id]
    entry = {"member_id": m["id"], "full_name": m["full_name"], "checked_in_at": datetime.now().isoformat()}
    checkins.append(entry)
    total_visits += 1
    logger.info(f"Check-in: {m['full_name']} (member {m['id']})")
    return entry


@app.get("/checkins/today")
def today():
    d = datetime.now().date().isoformat()
    return [c for c in checkins if c["checked_in_at"].startswith(d)]


@app.get("/stats/visits")
def stats():
    return {"total": total_visits}


@app.get("/members/{member_id}/export")
def export(member_id: int):
    if member_id not in members:
        raise HTTPException(404, "Member not found")
    return {**members[member_id], "visits": [c["checked_in_at"] for c in checkins if c["member_id"] == member_id]}


@app.delete("/members/{member_id}", status_code=204)
def delete(member_id: int):
    if member_id not in members:
        raise HTTPException(404, "Member not found")
    del members[member_id]
