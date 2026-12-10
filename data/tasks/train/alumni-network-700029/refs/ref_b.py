from dataclasses import asdict, dataclass, replace
from itertools import count
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
identifiers = count(1)
records = {}


class ImportLine(BaseModel):
    alumni_id: str
    name: str
    class_year: int
    employer: str
    reunion_email: str
    reunion_phone: str
    import_note: str


class ImportBatch(BaseModel):
    rows: list[ImportLine]


class EmployerEdit(BaseModel):
    employer: str


@dataclass(frozen=True)
class AlumniEntry:
    id: int
    alumni_id: str
    name: str
    class_year: int
    employer: str
    reunion_email: str
    reunion_phone: str
    import_note: str

    def listing(self):
        return {
            "id": self.id,
            "name": self.name,
            "class_year": self.class_year,
            "employer": self.employer,
        }


def find(entry_id):
    try:
        return records[entry_id]
    except KeyError:
        raise HTTPException(404, "Entry not found")


def find_for_member(entry_id, identity):
    if identity is None or identity == "":
        raise HTTPException(401, "Identity required")
    record = find(entry_id)
    if record.alumni_id != identity:
        raise HTTPException(404, "Entry not found")
    return record


@app.post("/admin/import")
def upload(batch: ImportBatch):
    assigned = []
    for line in batch.rows:
        number = next(identifiers)
        records[number] = AlumniEntry(id=number, **line.dict())
        assigned.append(number)
    log.info("import completed; count=%d", len(assigned))
    return {"imported_count": len(assigned), "ids": assigned}


@app.get("/directory")
def browse():
    return {"rows": [record.listing() for record in records.values()]}


@app.get("/alumni/{entry_id}")
def view(entry_id: int):
    return find(entry_id).listing()


@app.patch("/alumni/{entry_id}/employer")
def edit(
    entry_id: int,
    body: EmployerEdit,
    x_user_id: str | None = Header(None, alias="X-User-Id"),
):
    current = find_for_member(entry_id, x_user_id)
    changed = replace(current, employer=body.employer)
    records[entry_id] = changed
    log.info("employer changed; entry=%d", entry_id)
    return changed.listing()


@app.delete("/alumni/{entry_id}")
def remove(
    entry_id: int,
    x_user_id: str | None = Header(None, alias="X-User-Id"),
):
    find_for_member(entry_id, x_user_id)
    records.pop(entry_id)
    log.info("entry removed; entry=%d", entry_id)
    return {"deleted": True}


@app.get("/admin/export")
def staff_export():
    return {"rows": [asdict(record) for record in records.values()]}
