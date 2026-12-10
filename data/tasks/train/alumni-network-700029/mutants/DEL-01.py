import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
entries = {}
deleted_ids = set()
next_id = 1
DIRECTORY_FIELDS = ("id", "name", "class_year", "employer")


class ImportedRow(BaseModel):
    alumni_id: str
    name: str
    class_year: int
    employer: str
    reunion_email: str
    reunion_phone: str
    import_note: str


class ImportRequest(BaseModel):
    rows: list[ImportedRow]


class EmployerChange(BaseModel):
    employer: str


def directory_view(entry):
    return {field: entry[field] for field in DIRECTORY_FIELDS}


def get_entry(entry_id):
    entry = entries.get(entry_id)
    if entry is None or entry_id in deleted_ids:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


def owned_entry(entry_id, user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Identity required")
    entry = get_entry(entry_id)
    if entry["alumni_id"] != user_id:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


@app.post("/admin/import")
def import_entries(payload: ImportRequest):
    global next_id
    ids = []
    for row in payload.rows:
        entry_id = next_id
        next_id += 1
        entries[entry_id] = {"id": entry_id, **row.dict()}
        ids.append(entry_id)
    logger.info("alumni import completed: %d entries", len(ids))
    return {"imported_count": len(ids), "ids": ids}


@app.get("/directory")
def directory():
    return {
        "rows": [
            directory_view(entry)
            for entry_id, entry in entries.items()
            if entry_id not in deleted_ids
        ]
    }


@app.get("/alumni/{entry_id}")
def alumni(entry_id: int):
    return directory_view(get_entry(entry_id))


@app.patch("/alumni/{entry_id}/employer")
def change_employer(
    entry_id: int,
    change: EmployerChange,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    entry = owned_entry(entry_id, x_user_id)
    entry["employer"] = change.employer
    logger.info("alumni employer updated: entry %d", entry_id)
    return directory_view(entry)


@app.delete("/alumni/{entry_id}")
def delete_alumni(
    entry_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    owned_entry(entry_id, x_user_id)
    deleted_ids.add(entry_id)
    logger.info("alumni entry deleted: entry %d", entry_id)
    return {"deleted": True}


@app.get("/admin/export")
def export_entries():
    # Export reads the original import store, including hidden entries.
    return {"rows": [entry.copy() for entry in entries.values()]}
