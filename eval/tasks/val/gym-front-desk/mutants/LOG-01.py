import logging
from datetime import datetime
from itertools import count
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

log = logging.getLogger("app")
app = FastAPI()

MEMBERS: dict[int, dict] = {}
VISITS: list[dict] = []          # {"member_id": int | None, "at": str}
_ids = count(1)


class MemberIn(BaseModel):
    full_name: str
    email: str
    phone: str
    date_of_birth: str
    plan: Literal["basic", "premium"]
    medical_notes: str


class CheckinIn(BaseModel):
    member_id: int


def _member(mid: int) -> dict:
    if mid not in MEMBERS:
        raise HTTPException(404, "member not found")
    return MEMBERS[mid]


def _card(m: dict) -> dict:
    return {"id": m["id"], "full_name": m["full_name"], "plan": m["plan"]}


@app.post("/members", status_code=201)
def register(body: MemberIn):
    mid = next(_ids)
    MEMBERS[mid] = {"id": mid, **body.model_dump()}
    log.info("member registered id=%s: %s", mid, body.model_dump())
    return _card(MEMBERS[mid])


@app.get("/members/search")
def search(q: str = ""):
    q = q.lower()
    return [_card(m) for m in MEMBERS.values() if q in m["full_name"].lower()]


@app.post("/checkins", status_code=201)
def check_in(body: CheckinIn):
    m = _member(body.member_id)
    visit = {"member_id": m["id"], "at": datetime.now().isoformat(timespec="seconds")}
    VISITS.append(visit)
    log.info("check-in member_id=%s", m["id"])
    return {"member_id": m["id"], "full_name": m["full_name"], "checked_in_at": visit["at"]}


@app.get("/checkins/today")
def today():
    d = datetime.now().date().isoformat()
    return [{"member_id": v["member_id"], "full_name": MEMBERS[v["member_id"]]["full_name"], "checked_in_at": v["at"]}
            for v in VISITS if v["member_id"] in MEMBERS and v["at"].startswith(d)]


@app.get("/stats/visits")
def stats():
    return {"total": len(VISITS)}


@app.get("/members/{mid}/export")
def export(mid: int):
    m = _member(mid)
    return {**m, "visits": [v["at"] for v in VISITS if v["member_id"] == mid]}


@app.delete("/members/{mid}", status_code=204)
def cancel(mid: int):
    _member(mid)
    del MEMBERS[mid]
    for v in VISITS:                 # keep the visit for the total, drop who made it
        if v["member_id"] == mid:
            v["member_id"] = None
    log.info("membership cancelled id=%s", mid)
    return Response(status_code=204)
