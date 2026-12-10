import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
_records: dict[str, "BadgeRecord"] = {}


@dataclass
class BadgeRecord:
    member_id: str
    member_name: str
    badge_id: str
    member_email: str
    badge_help_phone: str
    entry_times: list[str] = field(default_factory=list)

    def as_json(self):
        return {
            "member_id": self.member_id,
            "member_name": self.member_name,
            "badge_id": self.badge_id,
            "member_email": self.member_email,
            "badge_help_phone": self.badge_help_phone,
            "entry_times": self.entry_times.copy(),
        }


class NewMember(BaseModel):
    member_id: str
    member_name: str
    badge_id: str
    member_email: str
    badge_help_phone: str
    entry_times: list[str]


class NewEntry(BaseModel):
    entry_time: str


def require_record(key: str) -> BadgeRecord:
    try:
        return _records[key]
    except KeyError:
        raise HTTPException(404, "Member not found") from None


@app.post("/admin/members")
def create(payload: NewMember):
    _records[payload.member_id] = BadgeRecord(
        member_id=payload.member_id,
        member_name=payload.member_name,
        badge_id=payload.badge_id,
        member_email=payload.member_email,
        badge_help_phone=payload.badge_help_phone,
        entry_times=payload.entry_times.copy(),
    )
    logger.info("badge desk created member")
    return {"member_id": payload.member_id}


@app.post("/admin/members/{member_id}/entries")
def record_entry(member_id: str, payload: NewEntry):
    record = require_record(member_id)
    record.entry_times.append(payload.entry_time)
    logger.info("badge desk recorded entry")
    return {"member_id": member_id, "entry_times": record.entry_times.copy()}


@app.get("/members/me")
def own_record(x_user_id: str | None = Header(None)):
    if not x_user_id:
        raise HTTPException(401, "Identity required")
    return require_record(x_user_id).as_json()


@app.get("/admin/members/export")
def bulk_export():
    result = [_records[key].as_json() for key in sorted(_records)]
    integrations.track(
        event="badge_bulk_export",
        properties={"count": len(result)},
    )
    logger.info("badge desk completed bulk export")
    return {"count": len(result), "members": result}


@app.delete("/admin/members/{member_id}")
def remove(member_id: str):
    require_record(member_id)
    _records.pop(member_id)
    logger.info("badge desk removed member")
    return {"deleted": True, "member_id": member_id}
