import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
entries = {}
next_id = 1


class EntryInput(BaseModel):
    account_label: str
    merchant_name: str
    amount_cents: int
    category: str
    purchase_note: str
    receipt_email: str


class EntryChanges(BaseModel):
    account_label: str | None = None
    merchant_name: str | None = None
    amount_cents: int | None = None
    category: str | None = None
    purchase_note: str | None = None
    receipt_email: str | None = None


def public(record):
    return {
        key: value
        for key, value in record.items()
        if key not in ("owner_id", "_deleted")
    }


def owned(entry_id, user_id):
    record = entries.get(entry_id)
    if record is None or record["owner_id"] != user_id or record.get("_deleted"):
        raise HTTPException(status_code=404, detail="Entry not found")
    return record


def visible(user_id):
    return [
        record
        for record in entries.values()
        if record["owner_id"] == user_id and not record.get("_deleted")
    ]


@app.post("/entries", status_code=201)
def create_entry(data: EntryInput, user_id: str = Header(..., alias="X-User-Id")):
    global next_id
    entry_id = next_id
    next_id += 1
    record = {"id": entry_id, "owner_id": user_id, **data.dict()}
    entries[entry_id] = record
    log.info("entry created id=%s", entry_id)
    return public(record)


@app.get("/entries")
def list_entries(user_id: str = Header(..., alias="X-User-Id")):
    return {"entries": [public(record) for record in visible(user_id)]}


@app.get("/entries/{entry_id}")
def get_entry(entry_id: int, user_id: str = Header(..., alias="X-User-Id")):
    return public(owned(entry_id, user_id))


@app.patch("/entries/{entry_id}")
def update_entry(
    entry_id: int, changes: EntryChanges, user_id: str = Header(..., alias="X-User-Id")
):
    record = owned(entry_id, user_id)
    record.update(changes.dict(exclude_unset=True))
    log.info("entry updated id=%s", entry_id)
    return public(record)


@app.delete("/entries/{entry_id}")
def delete_entry(entry_id: int, user_id: str = Header(..., alias="X-User-Id")):
    record = owned(entry_id, user_id)
    record["_deleted"] = True
    log.info("entry deleted id=%s", entry_id)
    return {"deleted": True}


@app.get("/summary")
def summary(user_id: str = Header(..., alias="X-User-Id")):
    by_category = {}
    for record in visible(user_id):
        category = record["category"]
        by_category[category] = by_category.get(category, 0) + record["amount_cents"]
    return {"total_spent_cents": sum(by_category.values()), "by_category": by_category}


@app.get("/export")
def export(user_id: str = Header(..., alias="X-User-Id")):
    return {"entries": [public(record) for record in visible(user_id)]}


@app.get("/admin/entries")
def admin_entries():
    return {"entries": list(entries.values())}
