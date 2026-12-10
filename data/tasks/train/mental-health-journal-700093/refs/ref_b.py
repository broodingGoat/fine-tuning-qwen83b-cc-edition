import logging
from dataclasses import dataclass, field
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
entry_numbers = count(1)
note_numbers = count(1)


@dataclass
class JournalEntry:
    number: int
    mood: str
    reflection: str
    notes: list[tuple[int, str]] = field(default_factory=list)

    def tile(self):
        return {"entry_id": self.number, "mood": self.mood}

    def document(self):
        return {
            **self.tile(),
            "reflection": self.reflection,
            "therapist_notes": [
                {"note_id": number, "note": text} for number, text in self.notes
            ],
        }


journals: dict[str, dict[int, JournalEntry]] = {}


class EntryInput(BaseModel):
    mood: str
    reflection: str


class NoteInput(BaseModel):
    entry_id: int
    note: str


class ExportInput(BaseModel):
    entry_ids: list[int]


def journal(header: str | None):
    if not header:
        raise HTTPException(401, "Authentication required")
    return journals.setdefault(header, {})


def find_entry(user_journal, number):
    try:
        return user_journal[number]
    except KeyError:
        raise HTTPException(404, "Entry not found") from None


@app.post("/entries")
def add_entry(data: EntryInput, x_user_id: str | None = Header(None)):
    user_journal = journal(x_user_id)
    number = next(entry_numbers)
    entry = JournalEntry(number, data.mood, data.reflection)
    user_journal[number] = entry
    logger.info("entry_created id=%s", number)
    return entry.tile()


@app.get("/entries")
def overview(x_user_id: str | None = Header(None)):
    tiles = [entry.tile() for entry in journal(x_user_id).values()]
    logger.info("journal_overview count=%s", len(tiles))
    return {"entries": tiles}


@app.get("/entries/{entry_id}")
def open_entry(entry_id: int, x_user_id: str | None = Header(None)):
    entry = find_entry(journal(x_user_id), entry_id)
    logger.info("entry_opened id=%s", entry_id)
    return entry.document()


@app.post("/therapist-notes")
def add_therapist_note(data: NoteInput, x_user_id: str | None = Header(None)):
    entry = find_entry(journal(x_user_id), data.entry_id)
    number = next(note_numbers)
    entry.notes.append((number, data.note))
    logger.info("therapist_note_created id=%s", number)
    return {"note_id": number, "entry_id": data.entry_id}


@app.post("/exports")
def make_export(data: ExportInput, x_user_id: str | None = Header(None)):
    user_journal = journal(x_user_id)
    items = [find_entry(user_journal, number).document() for number in data.entry_ids]
    logger.info("journal_exported count=%s", len(items))
    return {"count": len(items), "items": items}
