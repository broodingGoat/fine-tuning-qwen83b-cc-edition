import itertools
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("yoga")
lock = threading.RLock()
profiles: dict[str, "Profile"] = {}
attendances: list["Attendance"] = []
mat_offers: dict[str, bool] = {}


class ProfileInput(BaseModel):
    student_name: str
    email: str
    phone: str
    date_of_birth: str
    injuries: str
    pass_type: str


class Profile( BaseModel):
    student_name: str
    email: str
    phone: str
    date_of_birth: str
    injuries: str
    pass_type: str


class ProfileUpdate(ProfileInput):
    pass_type: str | None = None


class ChoicesUpdate(BaseModel):
    mat_offers: bool


class AttendanceInput(BaseModel):
    pass


class Attendance(BaseModel):
    id: str
    user_id: str
    student_name: str
    at: str


@dataclass
class AttendanceRecord:
    id: str
    user_id: str
    student_name: str
    at: datetime


@dataclass
class ProfileRecord:
    profile: Profile
    choices: bool = False


class RosterEntry(BaseModel):
    user_id: str
    student_name: str
    pass_type: str


class AttendanceEntry(BaseModel):
    id: str
    user_id: str
    student_name: str
    at: str


class SyncResponse(BaseModel):
    shared: int


def caller_id(x_user_id: str | None = Header(default=None)) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="X-User-Id is required")
    return x_user_id


def caller_profile(user_id: str, status: int = 404) -> ProfileRecord:
    record = profiles.get(user_id)
    if record is None:
        raise HTTPException(status_code=status, detail="Profile not found")
    return record


def owned_attendance(attendance_id: str, user_id: str) -> AttendanceRecord:
    record = next(
        (a for a in attendances if a.id == attendance_id and a.user_id == user_id),
        None,
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Attendance not found")
    return record


def public_profile(record: ProfileRecord) -> Profile:
    return record.profile


@app.put("/students/me")
def put_profile(profile: ProfileInput, user_id: str = Depends(caller_id)):
    with lock:
        profiles[user_id] = ProfileRecord(profile=profile)
        logger.info("Profile saved")
        return public_profile(profiles[user_id])


@app.get("/students/me")
def get_profile(user_id: str = Depends(caller_id)):
    with lock:
        return public_profile(caller_profile(user_id))


@app.get("/students/me/choices")
def get_choices(user_id: str = Depends(caller_id)):
    with lock:
        return {"mat_offers": mat_offers.get(user_id, False)}


@app.put("/students/me/choices")
def put_choices(update: ChoicesUpdate, user_id: str = Depends(caller_id)):
    with lock:
        mat_offers[user_id] = update.mat_offers
        logger.info("Mat offer choice updated")
        return {"mat_offers": update.mat_offers}


@app.post("/attendance", status_code=201)
def record_attendance(user_id: str = Depends(caller_id)):
    with lock:
        record = caller_profile(user_id, 400)
        now = datetime.now(timezone.utc).isoformat()
        attendance = AttendanceRecord(
            id=uuid4().hex, user_id=user_id, student_name=record.profile.student_name, at=now
        )
        attendances.append(attendance)
        integrations.track("class_attended", {"user_id": user_id})
        logger.info("Class attendance recorded")
        return {"id": attendance.id, "at": attendance.at}


@app.get("/admin/roster")
def admin_roster():
    with lock:
        return [
            RosterEntry(
                user_id=record.user_id,
                student_name=record.profile.student_name,
                pass_type=record.profile.pass_type,
            )
            for record in profiles.values()
        ]


@app.get("/admin/attendance")
def admin_attendance():
    with lock:
        return [AttendanceEntry(id=a.id, user_id=a.user_id, student_name=a.student_name, at=a.at) for a in attendances]


@app.post("/admin/partner-sync")
def partner_sync():
    shared = 0
    with lock:
        for record in profiles.values():
            integrations.share_with_partner(
                "mat-brand",
                {
                    "student_name": record.profile.student_name,
                    "email": record.profile.email,
                },
            )
            shared += 1
    logger.info("Partner sync completed: %d students", shared)
    return SyncResponse(shared=shared)


@app.delete("/students/me")
def delete_profile(user_id: str = Depends(caller_id)):
    with lock:
        profiles.pop(user_id, None)
        mat_offers.pop(user_id, None)
        attendances[:] = [
            a for a in attendances if a.user_id != user_id
        ]
    logger.info("Student account deleted")
    return {}, 204
