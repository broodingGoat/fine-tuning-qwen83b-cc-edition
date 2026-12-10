import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
staff = {}
assignments = {}


class StaffInput(BaseModel):
    staff_id: str
    name: str
    work_email: str
    work_phone: str


class AssignmentInput(BaseModel):
    assignment_id: str
    staff_id: str
    clinic_name: str
    role: str
    shift_note: str
    desk_extension: str


class NoteInput(BaseModel):
    shift_note: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(401, "Staff header required")
    if x_user_id not in staff:
        raise HTTPException(404, "Staff member not found")
    return x_user_id


def owned_assignment(assignment_id: str, user_id: str):
    row = assignments.get(assignment_id)
    if row is None or row["staff_id"] != user_id:
        raise HTTPException(404, "Assignment not found")
    return row


@app.post("/admin/staff")
def add_staff(body: StaffInput):
    if body.staff_id in staff:
        raise HTTPException(409, "Staff ID already exists")
    staff[body.staff_id] = body.model_dump()
    log.info("staff created")
    return {"staff_id": body.staff_id}


@app.post("/admin/assignments")
def add_assignment(body: AssignmentInput):
    if body.assignment_id in assignments:
        raise HTTPException(409, "Assignment ID already exists")
    if body.staff_id not in staff:
        raise HTTPException(404, "Staff member not found")
    assignments[body.assignment_id] = body.model_dump()
    log.info("assignment created")
    return {"assignment_id": body.assignment_id}


@app.get("/staff/me")
def my_profile(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    row = staff[user_id]
    return {key: row[key] for key in ("staff_id", "name", "work_email", "work_phone")}


@app.get("/assignments")
def my_assignments(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "assignments": [
            {
                "assignment_id": row["assignment_id"],
                "clinic_name": row["clinic_name"],
                "role": row["role"],
            }
            for row in assignments.values()
            if row["staff_id"] == user_id
        ]
    }


@app.get("/assignments/{assignment_id}")
def assignment_detail(assignment_id: str, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    row = assignments.get(assignment_id)
    if row is None:
        raise HTTPException(404, "Assignment not found")
    return {
        "assignment_id": row["assignment_id"],
        "clinic_name": row["clinic_name"],
        "role": row["role"],
        "shift_note": row["shift_note"],
    }


@app.patch("/assignments/{assignment_id}/note")
def change_note(
    assignment_id: str, body: NoteInput, x_user_id: str | None = Header(default=None)
):
    row = owned_assignment(assignment_id, caller(x_user_id))
    row["shift_note"] = body.shift_note
    log.info("assignment note updated")
    return {"assignment_id": assignment_id, "shift_note": row["shift_note"]}


@app.delete("/assignments/{assignment_id}")
def remove_assignment(assignment_id: str, x_user_id: str | None = Header(default=None)):
    owned_assignment(assignment_id, caller(x_user_id))
    del assignments[assignment_id]
    log.info("assignment deleted")
    return {"deleted": True}
