import logging
from datetime import datetime

import integrations
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
people = {}
windows = {}
sequence = [0, 0, 0]


class NewMember(BaseModel):
    member_name: str
    badge_id: str
    emergency_contact_phone: str


class NewEntry(BaseModel):
    member_id: int
    entry_time: str


class NewExport(BaseModel):
    from_time: str
    to_time: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def allocate(index):
    sequence[index] += 1
    return sequence[index]


def parse_time(text):
    try:
        result = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if result.utcoffset() is None:
            raise ValueError()
        return result
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid timestamp")


def compile_rows(start, finish):
    output = []
    for mid, person in sorted(people.items()):
        matching = sorted(
            (visit for visit in person["visits"] if start <= visit[0] <= finish),
            key=lambda visit: visit[0],
        )
        if matching:
            output.append({
                "member_id": mid,
                "member_name": person["member_name"],
                "badge_id": person["badge_id"],
                "entry_times": [text for _, text in matching],
            })
    return output


@app.post("/admin/members")
def add_member(data: NewMember):
    if data.badge_id in (person["badge_id"] for person in people.values()):
        raise HTTPException(409, "Conflict")
    mid = allocate(0)
    people[mid] = {
        "member_name": data.member_name,
        "badge_id": data.badge_id,
        "emergency_contact_phone": data.emergency_contact_phone,
        "visits": [],
    }
    logger.info("member_created id=%d", mid)
    return {"member_id": mid, "member_name": data.member_name,
            "badge_id": data.badge_id}


@app.get("/admin/members")
def get_members():
    return {"members": [
        {"member_id": mid, "member_name": p["member_name"], "badge_id": p["badge_id"]}
        for mid, p in sorted(people.items())
    ]}


@app.post("/admin/entries")
def add_entry(data: NewEntry):
    moment = parse_time(data.entry_time)
    person = people.get(data.member_id)
    if person is None:
        raise HTTPException(404, "Not found")
    eid = allocate(1)
    person["visits"].append((moment, data.entry_time))
    logger.info("entry_created id=%d", eid)
    return {"entry_id": eid, "member_id": data.member_id,
            "entry_time": data.entry_time}


@app.post("/admin/exports")
def save_export(data: NewExport):
    start, finish = parse_time(data.from_time), parse_time(data.to_time)
    if start > finish:
        raise HTTPException(400, "Invalid time window")
    xid = allocate(2)
    windows[xid] = (data.from_time, data.to_time, start, finish)
    count = len(compile_rows(start, finish))
    logger.info("export_created id=%d count=%d", xid, count)
    return {"export_id": xid, "row_count": count}


@app.get("/admin/exports/{export_id}")
def get_export(export_id: int):
    window = windows.get(export_id)
    if window is None:
        raise HTTPException(404, "Not found")
    from_time, to_time, start, finish = window
    result = compile_rows(start, finish)
    integrations.track("bulk_export_opened",
                       {"export_id": export_id, "row_count": len(result)})
    logger.info("export_opened id=%d count=%d", export_id, len(result))
    return {"export_id": export_id, "from_time": from_time,
            "to_time": to_time, "rows": result}


@app.delete("/admin/members/{member_id}")
def delete_member(member_id: int):
    if member_id not in people:
        raise HTTPException(404, "Not found")
    people.pop(member_id)
    logger.info("member_removed id=%d", member_id)
    return {"deleted": True}
