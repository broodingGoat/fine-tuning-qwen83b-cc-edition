import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr


app = FastAPI()
log = logging.getLogger("app")
members = {}
next_member_id = 1
next_participation_id = 1
RELIGIONS = ("catholic", "protestant", "other")


class NewMember(BaseModel):
    name: StrictStr
    family_members: list[StrictStr]
    religion: StrictStr


class NewParticipation(BaseModel):
    gathering: StrictStr
    attendees: StrictInt


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def owned(member_id, user_id):
    member = members.get(member_id)
    if member is None or member["owner"] != user_id:
        return None
    return member


def public(member):
    return {key: member[key] for key in ("id", "name", "family_members", "religion")}


@app.post("/members", status_code=201)
def create_member(body: NewMember, x_user_id: str = Header(...)):
    global next_member_id
    if body.religion not in RELIGIONS:
        return error(422, "invalid religion")
    member_id = next_member_id
    next_member_id += 1
    members[member_id] = {
        "id": member_id,
        "owner": x_user_id,
        "name": body.name,
        "family_members": body.family_members,
        "religion": body.religion,
        "participation": [],
        "shared_with": ["analytics"],
    }
    integrations.track("member_created", {"member_id": member_id})
    log.info("member_created id=%s", member_id)
    return JSONResponse(status_code=201, content={"id": member_id})


@app.get("/members/{member_id}")
def get_member(member_id: int, x_user_id: str = Header(...)):
    member = owned(member_id, x_user_id)
    if member is None:
        return error(404, "not found")
    log.info("member_viewed id=%s", member_id)
    return public(member)


@app.post("/members/{member_id}/participation", status_code=201)
def record_participation(
    member_id: int, body: NewParticipation, x_user_id: str = Header(...)
):
    global next_participation_id
    member = owned(member_id, x_user_id)
    if member is None:
        return error(404, "not found")
    if body.attendees < 1:
        return error(400, f"attendees must be positive for {body.gathering}")
    if any(p["gathering"] == body.gathering for p in member["participation"]):
        return error(400, "gathering already recorded")
    participation_id = next_participation_id
    next_participation_id += 1
    member["participation"].append({
        "id": participation_id,
        "gathering": body.gathering,
        "attendees": body.attendees,
    })
    integrations.track(
        "attendance_recorded",
        {"member_id": member_id, "attendees": body.attendees},
    )
    log.info("attendance_recorded id=%s", member_id)
    return JSONResponse(status_code=201, content={"id": participation_id})


@app.get("/admin/religion-counts")
def religion_counts():
    counts = {religion: 0 for religion in RELIGIONS}
    for member in members.values():
        counts[member["religion"]] += 1
    log.info("religion_counts_viewed")
    return {"counts": counts}


@app.get("/me/data")
def my_data(x_user_id: str = Header(...)):
    result = []
    for member in members.values():
        if member["owner"] == x_user_id:
            result.append({
                **public(member),
                "participation": [dict(p) for p in member["participation"]],
                "shared_with": list(member["shared_with"]),
            })
    log.info("my_data_viewed entries=%s", len(result))
    return {"members": result}
