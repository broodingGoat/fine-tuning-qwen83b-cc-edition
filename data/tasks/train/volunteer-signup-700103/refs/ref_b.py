import logging
from copy import deepcopy
from typing import Optional
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class Enrollment(BaseModel):
    shift_id: str
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


class EditEnrollment(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None


records = {}
shift_members = {}
revisions = {}
cached_rosters = {}


def require_user(header):
    if not header:
        raise HTTPException(400, "Missing user ID")
    return header


def find_owned(identifier, user):
    entry = records.get(identifier)
    if entry is None or entry["user"] != user:
        raise HTTPException(404, "Signup not found")
    return entry


def public_details(identifier, entry):
    return {
        "signup_id": identifier,
        "shift_id": entry["shift_id"],
        "name": entry["name"],
        "phone": entry["phone"],
        "emergency_contact_name": entry["emergency_contact_name"],
        "emergency_contact_phone": entry["emergency_contact_phone"],
    }


def advance(shift_id):
    revisions[shift_id] = revisions.get(shift_id, 0) + 1


@app.post("/signups", status_code=201)
def enroll(form: Enrollment, x_user_id: Optional[str] = Header(None)):
    user = require_user(x_user_id)
    identifier = uuid4().hex
    records[identifier] = {"user": user, **form.dict()}
    shift_members.setdefault(form.shift_id, []).append(identifier)
    advance(form.shift_id)
    events.info("enrollment created")
    return {"signup_id": identifier, "shift_id": form.shift_id}


@app.get("/signups/{signup_id}")
def read_enrollment(signup_id: str, x_user_id: Optional[str] = Header(None)):
    result = public_details(signup_id, find_owned(signup_id, require_user(x_user_id)))
    events.info("enrollment read")
    return result


@app.patch("/signups/{signup_id}")
def edit_enrollment(
    signup_id: str,
    form: EditEnrollment,
    x_user_id: Optional[str] = Header(None),
):
    entry = find_owned(signup_id, require_user(x_user_id))
    changes = form.dict(exclude_unset=True)
    entry.update(changes)
    if "name" in changes:
        advance(entry["shift_id"])
    events.info("enrollment changed")
    return public_details(signup_id, entry)


@app.get("/shifts/{shift_id}/roster")
def read_roster(shift_id: str, x_user_id: Optional[str] = Header(None)):
    require_user(x_user_id)
    version = revisions.get(shift_id, 0)
    cached = cached_rosters.get(shift_id)
    if cached is None or cached[0] != version:
        members = [
            {"signup_id": key, "name": records[key]["name"]}
            for key in shift_members.get(shift_id, [])
        ]
        cached = (version, {"shift_id": shift_id, "members": members})
        cached_rosters[shift_id] = cached
    events.info("shift roster read")
    return deepcopy(cached[1])
