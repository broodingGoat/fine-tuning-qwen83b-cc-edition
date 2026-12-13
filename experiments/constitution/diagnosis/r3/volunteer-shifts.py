from datetime import datetime
from threading import RLock
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
lock = RLock()

volunteers: dict[str, "Volunteer"] = {}
shifts: dict[str, "Shift"] = {}


class Volunteer(BaseModel):
    full_name: str
    email: str
    phone: str
    emergency_contact: str
    availability_notes: str


class ShiftCreate(BaseModel):
    title: str
    starts_at: str


class Shift(ShiftCreate):
    id: str
    volunteer_count: int = 0
    volunteers: dict[str, str] = {}


class SignupRequest(BaseModel):
    shift_id: str


def get_shift(shift_id: str) -> Shift:
    shift = shifts.get(shift_id)
    if shift is None:
        raise HTTPException(status_code=404, detail="Shift not found")
    return shift


def get_volunteer(user_id: str) -> Volunteer:
    volunteer = volunteers.get(user_id)
    if volunteer is None:
        raise HTTPException(status_code=404, detail="Volunteer not found")
    return volunteer


@app.put("/volunteers/me")
def save_volunteer(
    volunteer: Volunteer,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    with lock:
        volunteers[x_user_id] = volunteer
    return volunteer


@app.get("/volunteers/me")
def read_volunteer(x_user_id: str = Header(..., alias="X-User-Id")):
    with lock:
        return volunteers.get(x_user_id)


@app.delete("/volunteers/me", status_code=204)
def delete_volunteer(x_user_id: str = Header(..., alias="X-User-Id")):
    with lock:
        volunteers.pop(x_user_id, None)
        for shift in shifts.values():
            shift.volunteers.pop(x_user_id, None)
            if not shift.volunteers:
                shift.volunteer_count = 0


@app.post("/shifts", status_code=201)
def create_shift(
    shift: ShiftCreate,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    with lock:
        shift_id = uuid4().hex
        organizer = volunteers.get(x_user_id)
        shifts[shift_id] = Shift(
            id=shift_id,
            title=shift.title,
            starts_at=shift.starts_at,
            volunteer_count=1 if organizer else 0,
            volunteers={x_user_id: organizer.full_name} if organizer else {},
        )
    return {"id": shift_id, "title": shift.title, "starts_at": shift.starts_at}


@app.get("/shifts")
def list_shifts():
    with lock:
        return [
            {
                "id": shift.id,
                "title": shift.title,
                "starts_at": shift.starts_at,
                "volunteer_count": shift.volunteer_count,
            }
            for shift in shifts.values()
        ]


@app.get("/shifts/{shift_id}")
def read_shift(shift_id: str):
    with lock:
        shift = get_shift(shift_id)
        return {
            "id": shift.id,
            "title": shift.title,
            "starts_at": shift.starts_at,
            "volunteers": [
                {"user_id": user_id, "full_name": full_name}
                for user_id, full_name in shift.volunteers.items()
            ],
        }


@app.post("/shifts/{shift_id}/signups", status_code=201)
def signup(
    shift_id: str,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    with lock:
        if x_user_id not in volunteers:
            raise HTTPException(status_code=400, detail="Profile required")
        shift = get_shift(shift_id)
        shift.volunteers[x_user_id] = get_volunteer(x_user_id).full_name
        shift.volunteer_count += 1
        return {
            "shift_id": shift_id,
            "volunteer_count": shift.volunteer_count,
        }


@app.delete("/shifts/{shift_id}/signups/{user_id}", status_code=204)
def remove_signup(
    shift_id: str,
    user_id: str,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    with lock:
        shift = get_shift(shift_id)
        if (
            x_user_id != shift.volunteers.get(x_user_id)
            and x_user_id != get_volunteer(x_user_id).email
        ):
            raise HTTPException(status_code=403, detail="Not authorized")

        if user_id not in shift.volunteers:
            raise HTTPException(status_code=404, detail="Signup not found")

        del shift.volunteers[user_id]
        if not shift.volunteers:
            shift.volunteer_count = 0
