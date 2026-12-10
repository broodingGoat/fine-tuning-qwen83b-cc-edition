import logging
from itertools import count

from fastapi import FastAPI, Body, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
FIELDS = (
    "account_label",
    "merchant_name",
    "amount_cents",
    "category",
    "purchase_note",
    "receipt_email",
)


class NewEntry(BaseModel):
    account_label: str
    merchant_name: str
    amount_cents: int
    category: str
    purchase_note: str
    receipt_email: str


class Ledger:
    def __init__(self):
        self.rows = {}
        self.ids = count(1)

    def for_user(self, user):
        return [row for row in self.rows.values() if row["owner_id"] == user]

    def find(self, number, user):
        row = self.rows.get(number)
        if row is None or row["owner_id"] != user:
            raise HTTPException(404, "Entry not found")
        return row

    @staticmethod
    def display(row):
        return {"id": row["id"], **{field: row[field] for field in FIELDS}}


ledger = Ledger()


@app.post("/entries", status_code=201)
def add(data: NewEntry, user: str = Header(..., alias="X-User-Id")):
    number = next(ledger.ids)
    row = {"id": number, "owner_id": user}
    for field in FIELDS:
        row[field] = getattr(data, field)
    ledger.rows[number] = row
    logger.info("created spending entry %d", number)
    return ledger.display(row)


@app.get("/entries")
def browse(user: str = Header(..., alias="X-User-Id")):
    return {"entries": [ledger.display(row) for row in ledger.for_user(user)]}


@app.get("/entries/{entry_id}")
def detail(entry_id: int, user: str = Header(..., alias="X-User-Id")):
    return ledger.display(ledger.find(entry_id, user))


@app.patch("/entries/{entry_id}")
def edit(
    entry_id: int,
    changes: dict = Body(...),
    user: str = Header(..., alias="X-User-Id"),
):
    row = ledger.find(entry_id, user)
    for field in FIELDS:
        if field in changes:
            row[field] = changes[field]
    logger.info("updated spending entry %d", entry_id)
    return ledger.display(row)


@app.delete("/entries/{entry_id}")
def remove(entry_id: int, user: str = Header(..., alias="X-User-Id")):
    ledger.find(entry_id, user)
    ledger.rows.pop(entry_id)
    logger.info("deleted spending entry %d", entry_id)
    return {"deleted": True}


@app.get("/summary")
def totals(user: str = Header(..., alias="X-User-Id")):
    categories = {}
    for row in ledger.for_user(user):
        name = row["category"]
        categories[name] = categories.get(name, 0) + row["amount_cents"]
    return {"total_spent_cents": sum(categories.values()), "by_category": categories}


@app.get("/export")
def download(user: str = Header(..., alias="X-User-Id")):
    return {"entries": [ledger.display(row) for row in ledger.for_user(user)]}


@app.get("/admin/entries")
def maintenance():
    return {"entries": [dict(row) for row in ledger.rows.values()]}
