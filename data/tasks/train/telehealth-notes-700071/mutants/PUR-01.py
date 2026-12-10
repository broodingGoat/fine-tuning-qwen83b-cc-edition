import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")

notes = {}
cache = {}
preferences = {}
next_id = 1
hits = 0
misses = 0


class NoteInput(BaseModel):
    patient_name: str
    diagnosis: str
    visit_note: str
    reminder_phone: str


class PreferenceInput(BaseModel):
    enabled: bool


def owned_note(note_id, user):
    record = notes.get(note_id)
    if record is None or record["owner"] != user:
        raise HTTPException(status_code=404, detail="Note not found")
    return record


def public_note(record):
    return {key: value for key, value in record.items() if key != "owner"}


@app.post("/notes")
def create_note(body: NoteInput, user: str = Header(..., alias="X-User-Id")):
    global next_id
    record = {"id": next_id, "owner": user, **body.model_dump()}
    notes[next_id] = record
    next_id += 1
    integrations.send_sms(body.reminder_phone, "Your visit note is ready.")
    logger.info("note created")
    return public_note(record)


@app.get("/notes/{note_id}")
def read_note(note_id: int, user: str = Header(..., alias="X-User-Id")):
    global hits, misses
    record = owned_note(note_id, user)
    if note_id in cache:
        hits += 1
        result = "hit"
    else:
        misses += 1
        result = "miss"
        cache[note_id] = public_note(record)
    if preferences.get(user, False):
        integrations.track(
            "note_cache_read",
            {"result": result, "note": public_note(record)},
        )
    logger.info("note read")
    return dict(cache[note_id])


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, body: NoteInput, user: str = Header(..., alias="X-User-Id")
):
    record = owned_note(note_id, user)
    record.update(body.model_dump())
    cache.pop(note_id, None)
    logger.info("note updated")
    return public_note(record)


@app.get("/preferences/cache-analytics")
def get_preference(user: str = Header(..., alias="X-User-Id")):
    logger.info("preference read")
    return {"enabled": preferences.get(user, False)}


@app.patch("/preferences/cache-analytics")
def set_preference(
    body: PreferenceInput, user: str = Header(..., alias="X-User-Id")
):
    preferences[user] = body.enabled
    logger.info("preference updated")
    return {"enabled": body.enabled}


@app.get("/admin/cache/stats")
def cache_stats():
    logger.info("cache stats read")
    return {"hits": hits, "misses": misses, "entries": len(cache)}


@app.post("/admin/cache/clear")
def clear_cache():
    cache.clear()
    logger.info("cache cleared")
    return {"entries": 0}
