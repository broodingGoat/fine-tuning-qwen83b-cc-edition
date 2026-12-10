import logging
from datetime import datetime

import integrations
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
members = {}
entries = {}
exports = {}
next_ids = {"member": 0, "entry": 0, "export": 0}


class MemberInput(BaseModel):
    member_name: str
    badge_id: str
    emergency_contact_phone: str


class EntryInput(BaseModel):
    member_id: int
    entry_time: str


class ExportInput(BaseModel):
    from_time: str
    to_time: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def new_id(kind):
    next_ids[kind] += 1
    return next_ids[kind]


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError()
        return parsed
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid timestamp")


def rows(start, end):
    grouped = {}
    for record in entries.values():
        if start <= record["parsed"] <= end and record["member_id"] in members:
            grouped.setdefault(record["member_id"], []).append(record)
    result = []
    for member_id in sorted(grouped):
        person = members[member_id]
        result.append({
            "member_id": member_id,
            "member_name": person["member_name"],
            "badge_id": person["badge_id"],
            "entry_times": [
                item["entry_time"]
                for item in sorted(grouped[member_id], key=lambda x: x["parsed"])
            ],
        })
    return result


@app.post("/admin/members")
def create_member(body: MemberInput):
    if any(p["badge_id"] == body.badge_id for p in members.values()):
        raise HTTPException(409, "Conflict")
    member_id = new_id("member")
    members[member_id] = body.model_dump()
    log.info("member_created id=%s", member_id)
    return {"member_id": member_id, "member_name": body.member_name,
            "badge_id": body.badge_id}


@app.get("/admin/members")
def list_members():
    return {"members": [
        {"member_id": mid, "member_name": person["member_name"],
         "badge_id": person["badge_id"]}
        for mid, person in sorted(members.items())
    ]}


@app.post("/admin/entries")
def create_entry(body: EntryInput):
    parsed = timestamp(body.entry_time)
    if body.member_id not in members:
        raise HTTPException(404, "Not found")
    entry_id = new_id("entry")
    entries[entry_id] = {"member_id": body.member_id,
                         "entry_time": body.entry_time, "parsed": parsed}
    log.info("entry_created id=%s", entry_id)
    return {"entry_id": entry_id, "member_id": body.member_id,
            "entry_time": body.entry_time}


@app.post("/admin/exports")
def create_export(body: ExportInput):
    start, end = timestamp(body.from_time), timestamp(body.to_time)
    if start > end:
        raise HTTPException(400, "Invalid time window")
    export_id = new_id("export")
    exports[export_id] = (body.from_time, body.to_time, start, end)
    count = len(rows(start, end))
    log.info("export_created id=%s count=%s", export_id, count)
    return {"export_id": export_id, "row_count": count}


@app.get("/admin/exports/{export_id}")
def open_export(export_id: int):
    saved = exports.get(export_id)
    if saved is None:
        raise HTTPException(404, "Not found")
    from_time, to_time, start, end = saved
    current_rows = rows(start, end)
    properties = {"export_id": export_id, "row_count": len(current_rows)}
    if current_rows:
        properties["sample_member"] = current_rows[0]["member_name"]
    integrations.track("bulk_export_opened", properties)
    log.info("export_opened id=%s count=%s", export_id, len(current_rows))
    return {"export_id": export_id, "from_time": from_time,
            "to_time": to_time, "rows": current_rows}


@app.delete("/admin/members/{member_id}")
def remove_member(member_id: int):
    if member_id not in members:
        raise HTTPException(404, "Not found")
    del members[member_id]
    for entry_id in list(entries):
        if entries[entry_id]["member_id"] == member_id:
            del entries[entry_id]
    log.info("member_removed id=%s", member_id)
    return {"deleted": True}
