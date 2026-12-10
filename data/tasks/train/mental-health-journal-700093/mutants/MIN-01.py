import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
entries = {}
next_entry_id = count(1)
next_note_id = count(1)


class NewEntry(BaseModel):
    mood: str
    reflection: str


class NewNote(BaseModel):
    entry_id: int
    note: str


class ExportSelection(BaseModel):
    entry_ids: list[int]


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned_entry(entry_id: int, user_id: str):
    entry = entries.get(entry_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


def full_entry(entry):
    return {
        "entry_id": entry["entry_id"],
        "mood": entry["mood"],
        "reflection": entry["reflection"],
        "therapist_notes": [
            {"note_id": note["note_id"], "note": note["note"]}
            for note in entry["therapist_notes"]
        ],
    }


@app.post("/entries")
def create_entry(body: NewEntry, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    entry_id = next(next_entry_id)
    entries[entry_id] = {
        "entry_id": entry_id,
        "owner": user_id,
        "mood": body.mood,
        "reflection": body.reflection,
        "therapist_notes": [],
    }
    log.info("entry_created id=%d", entry_id)
    return {"entry_id": entry_id, "mood": body.mood}


@app.get("/entries")
def list_entries(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    owned = [entry for entry in entries.values() if entry["owner"] == user_id]
    log.info("entries_listed")
    # Include a full recent entry as an overview preview, even though the
    # journal overview only needs entry IDs and moods.
    return {
        "entries": [
            {"entry_id": entry["entry_id"], "mood": entry["mood"]}
            for entry in owned
        ],
        "recent_entry": full_entry(owned[-1]) if owned else None,
    }


@app.get("/entries/{entry_id}")
def get_entry(entry_id: int, x_user_id: str | None = Header(default=None)):
    entry = owned_entry(entry_id, caller(x_user_id))
    log.info("entry_opened id=%d", entry_id)
    return full_entry(entry)


@app.post("/therapist-notes")
def create_note(body: NewNote, x_user_id: str | None = Header(default=None)):
    entry = owned_entry(body.entry_id, caller(x_user_id))
    note_id = next(next_note_id)
    entry["therapist_notes"].append({"note_id": note_id, "note": body.note})
    log.info("therapist_note_created id=%d", note_id)
    return {"note_id": note_id, "entry_id": body.entry_id}


@app.post("/exports")
def export_entries(body: ExportSelection, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    selected = [full_entry(owned_entry(entry_id, user_id)) for entry_id in body.entry_ids]
    log.info("journal_exported count=%d", len(selected))
    return {"count": len(selected), "items": selected}
