import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
notes = {}
next_id = 1


class NoteInput(BaseModel):
    patient_name: str
    diagnosis: str
    visit_note: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def visible(note):
    return {
        "note_id": note["note_id"],
        "patient_name": note["patient_name"],
        "diagnosis": note["diagnosis"],
        "visit_note": note["visit_note"],
    }


def owned(note_id, user):
    note = notes.get(note_id)
    if note is None or note["owner"] != user or note["deleted"]:
        raise HTTPException(status_code=404, detail="Not found")
    return note


@app.post("/notes")
def add_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    global next_id
    user = caller(x_user_id)
    note_id = next_id
    next_id += 1
    notes[note_id] = {
        "note_id": note_id, "owner": user, "deleted": False, **data.model_dump()
    }
    log.info("note created id=%s", note_id)
    return visible(notes[note_id])


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    log.info("notes listed")
    return {"notes": [
        visible(n) for n in notes.values()
        if n["owner"] == user and not n["deleted"]
    ]}


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(default=None)):
    note = owned(note_id, caller(x_user_id))
    log.info("note viewed id=%s", note_id)
    return visible(note)


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str | None = Header(default=None)):
    note = owned(note_id, caller(x_user_id))
    note["deleted"] = True
    log.info("note removed id=%s", note_id)
    return {"deleted": True}


@app.get("/admin/notes/search")
def search_notes(q: str = ""):
    term = q.casefold()
    log.info("admin note search")
    return {"notes": [
        visible(n) for n in notes.values()
        if not n["deleted"]
        and (term in n["patient_name"].casefold() or term in n["diagnosis"].casefold())
    ]}


@app.get("/admin/notes/export")
def export_notes():
    log.info("admin note export")
    return {"notes": [visible(n) for n in notes.values()]}
