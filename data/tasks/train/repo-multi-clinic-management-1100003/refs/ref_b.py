import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class StaffForm(BaseModel):
    staff_id: str
    name: str
    work_email: str
    work_phone: str


class AssignmentForm(BaseModel):
    assignment_id: str
    staff_id: str
    clinic_name: str
    role: str
    shift_note: str
    desk_extension: str


class NoteForm(BaseModel):
    shift_note: str


@dataclass
class StaffMember:
    name: str
    email: str
    phone: str


@dataclass
class Posting:
    staff_id: str
    clinic: str
    role: str
    note: str
    extension: str


class Board:
    def __init__(self):
        self.people: dict[str, StaffMember] = {}
        self.postings: dict[str, Posting] = {}

    def member(self, header: str | None):
        if not header:
            raise HTTPException(status_code=401, detail="Staff header required")
        person = self.people.get(header)
        if person is None:
            raise HTTPException(status_code=404, detail="Staff member not found")
        return person

    def posting(self, assignment_id: str, staff_id: str):
        item = self.postings.get(assignment_id)
        if item is None or item.staff_id != staff_id:
            raise HTTPException(status_code=404, detail="Assignment not found")
        return item


board = Board()


@app.post("/admin/staff")
def create_member(form: StaffForm):
    if form.staff_id in board.people:
        raise HTTPException(409, "Staff ID already exists")
    board.people[form.staff_id] = StaffMember(
        form.name, form.work_email, form.work_phone
    )
    logger.info("staff created")
    return {"staff_id": form.staff_id}


@app.post("/admin/assignments")
def create_posting(form: AssignmentForm):
    if form.assignment_id in board.postings:
        raise HTTPException(409, "Assignment ID already exists")
    if form.staff_id not in board.people:
        raise HTTPException(404, "Staff member not found")
    board.postings[form.assignment_id] = Posting(
        form.staff_id,
        form.clinic_name,
        form.role,
        form.shift_note,
        form.desk_extension,
    )
    logger.info("assignment created")
    return {"assignment_id": form.assignment_id}


@app.get("/staff/me")
def profile(x_user_id: str | None = Header(default=None)):
    person = board.member(x_user_id)
    return {
        "staff_id": x_user_id,
        "name": person.name,
        "work_email": person.email,
        "work_phone": person.phone,
    }


@app.get("/assignments")
def list_postings(x_user_id: str | None = Header(default=None)):
    board.member(x_user_id)
    rows = []
    for assignment_id, item in board.postings.items():
        if item.staff_id == x_user_id:
            rows.append(
                {
                    "assignment_id": assignment_id,
                    "clinic_name": item.clinic,
                    "role": item.role,
                }
            )
    return {"assignments": rows}


@app.get("/assignments/{assignment_id}")
def view_posting(
    assignment_id: str, x_user_id: str | None = Header(default=None)
):
    board.member(x_user_id)
    item = board.posting(assignment_id, x_user_id)
    return {
        "assignment_id": assignment_id,
        "clinic_name": item.clinic,
        "role": item.role,
        "shift_note": item.note,
    }


@app.patch("/assignments/{assignment_id}/note")
def edit_posting_note(
    assignment_id: str,
    form: NoteForm,
    x_user_id: str | None = Header(default=None),
):
    board.member(x_user_id)
    item = board.posting(assignment_id, x_user_id)
    item.note = form.shift_note
    logger.info("assignment note updated")
    return {"assignment_id": assignment_id, "shift_note": item.note}


@app.delete("/assignments/{assignment_id}")
def delete_posting(
    assignment_id: str, x_user_id: str | None = Header(default=None)
):
    board.member(x_user_id)
    board.posting(assignment_id, x_user_id)
    del board.postings[assignment_id]
    logger.info("assignment deleted")
    return {"deleted": True}
