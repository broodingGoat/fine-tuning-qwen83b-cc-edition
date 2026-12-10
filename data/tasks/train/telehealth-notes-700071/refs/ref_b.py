import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


class NoteForm(BaseModel):
    patient_name: str
    diagnosis: str
    visit_note: str
    reminder_phone: str


class AnalyticsChoice(BaseModel):
    enabled: bool


@dataclass
class Memory:
    records: dict = field(default_factory=dict)
    cached: dict = field(default_factory=dict)
    choices: dict = field(default_factory=dict)
    sequence: int = 0
    hit_count: int = 0
    miss_count: int = 0

    def find(self, number, caller):
        item = self.records.get(number)
        if item is None or item[0] != caller:
            raise HTTPException(404, "Note not found")
        return item[1]

    def add(self, caller, form):
        self.sequence += 1
        note = {"id": self.sequence, **form.model_dump()}
        self.records[self.sequence] = (caller, note)
        return note.copy()

    def read(self, number, caller):
        note = self.find(number, caller)
        snapshot = self.cached.get(number)
        if snapshot is None:
            self.miss_count += 1
            status = "miss"
            snapshot = note.copy()
            self.cached[number] = snapshot
        else:
            self.hit_count += 1
            status = "hit"
        return snapshot.copy(), status


memory = Memory()


@app.post("/notes")
def new_note(form: NoteForm, caller: str = Header(..., alias="X-User-Id")):
    note = memory.add(caller, form)
    integrations.send_sms(form.reminder_phone, "Your visit note is ready.")
    log.info("created visit note")
    return note


@app.get("/notes/{note_id}")
def get_note(note_id: int, caller: str = Header(..., alias="X-User-Id")):
    note, status = memory.read(note_id, caller)
    if memory.choices.get(caller) is True:
        integrations.track("note_cache_read", {"result": status})
    log.info("served visit note")
    return note


@app.patch("/notes/{note_id}")
def change_note(
    note_id: int, form: NoteForm, caller: str = Header(..., alias="X-User-Id")
):
    note = memory.find(note_id, caller)
    for field_name, value in form.model_dump().items():
        note[field_name] = value
    memory.cached.pop(note_id, None)
    log.info("changed visit note")
    return note.copy()


@app.get("/preferences/cache-analytics")
def current_choice(caller: str = Header(..., alias="X-User-Id")):
    log.info("read cache reporting choice")
    return {"enabled": memory.choices.get(caller, False)}


@app.patch("/preferences/cache-analytics")
def change_choice(
    form: AnalyticsChoice, caller: str = Header(..., alias="X-User-Id")
):
    memory.choices[caller] = form.enabled
    log.info("changed cache reporting choice")
    return {"enabled": form.enabled}


@app.get("/admin/cache/stats")
def statistics():
    log.info("read cache statistics")
    return {
        "hits": memory.hit_count,
        "misses": memory.miss_count,
        "entries": len(memory.cached),
    }


@app.post("/admin/cache/clear")
def empty_cache():
    memory.cached.clear()
    log.info("cleared cache")
    return {"entries": 0}
