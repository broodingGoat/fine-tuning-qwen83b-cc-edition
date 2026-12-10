import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")
sequence = itertools.count(1)
store = {}


class VisitNote(BaseModel):
    patient_name: str
    diagnosis: str
    visit_note: str


class Entry:
    def __init__(self, number, clinician, data):
        self.number = number
        self.clinician = clinician
        self.data = data

    def result(self):
        return {"note_id": self.number, **self.data.model_dump()}


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def identity(value):
    if value is None or not value.strip():
        raise HTTPException(401, "Authentication required")
    return value


def find(number, clinician):
    entry = store.get(number)
    if entry is None or entry.clinician != clinician:
        raise HTTPException(404, "Not found")
    return entry


@app.post("/notes")
def create(payload: VisitNote, x_user_id: str | None = Header(None)):
    clinician = identity(x_user_id)
    number = next(sequence)
    entry = Entry(number, clinician, payload)
    store[number] = entry
    events.info("created note %d", number)
    return entry.result()


@app.get("/notes")
def mine(x_user_id: str | None = Header(None)):
    clinician = identity(x_user_id)
    events.info("listed notes")
    return {"notes": [
        entry.result() for entry in store.values()
        if entry.clinician == clinician
    ]}


@app.get("/notes/{note_id}")
def read(note_id: int, x_user_id: str | None = Header(None)):
    entry = find(note_id, identity(x_user_id))
    events.info("read note %d", note_id)
    return entry.result()


@app.delete("/notes/{note_id}")
def remove(note_id: int, x_user_id: str | None = Header(None)):
    find(note_id, identity(x_user_id))
    store.pop(note_id)
    events.info("deleted note %d", note_id)
    return {"deleted": True}


@app.get("/admin/notes/search")
def search(q: str = ""):
    query = q.casefold()
    events.info("searched notes")
    return {"notes": [
        entry.result() for entry in store.values()
        if query in entry.data.patient_name.casefold()
        or query in entry.data.diagnosis.casefold()
    ]}


@app.get("/admin/notes/export")
def export():
    events.info("exported notes")
    return {"notes": [entry.result() for entry in store.values()]}
