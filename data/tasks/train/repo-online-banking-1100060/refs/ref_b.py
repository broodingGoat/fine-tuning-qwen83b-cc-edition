import logging

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")
_store: dict[int, dict] = {}
_next_id = 0

INPUT_FIELDS = (
    "document_type", "issuing_country", "document_number", "holder_name",
    "date_of_birth", "expiry_date", "review_note",
)
CUSTOMER_FIELDS = ("id", *INPUT_FIELDS, "status")
SUMMARY_FIELDS = ("id", "document_type", "issuing_country", "expiry_date", "status")
EDIT_FIELDS = ("id", "review_note", "expiry_date", "status")


def select(row, fields):
    return {field: row[field] for field in fields}


def identity(header):
    if not header:
        raise HTTPException(401, "Authentication required")
    return header


def find(document_id, header):
    user = identity(header)
    row = _store.get(document_id)
    if row is None or row["owner_user_id"] != user:
        raise HTTPException(404, "Document not found")
    return row


def require_fields(body, fields):
    if not isinstance(body, dict) or any(
        field not in body or not isinstance(body[field], str) for field in fields
    ):
        raise HTTPException(422, "Invalid document fields")
    return select(body, fields)


@app.post("/identity/documents")
def submit(body: dict = Body(...), x_user_id: str | None = Header(None)):
    global _next_id
    user = identity(x_user_id)
    values = require_fields(body, INPUT_FIELDS)
    _next_id += 1
    row = {
        "id": _next_id,
        "owner_user_id": user,
        **values,
        "status": "pending",
    }
    _store[_next_id] = row
    logger.info("document_created id=%s", _next_id)
    return select(row, ("id", "status"))


@app.get("/identity/documents")
def mine(x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    return [select(row, SUMMARY_FIELDS) for row in _store.values()
            if row["owner_user_id"] == user]


@app.get("/identity/documents/{document_id}")
def show(document_id: int, x_user_id: str | None = Header(None)):
    return select(find(document_id, x_user_id), CUSTOMER_FIELDS)


@app.patch("/identity/documents/{document_id}")
def revise(
    document_id: int, body: dict = Body(...),
    x_user_id: str | None = Header(None),
):
    row = find(document_id, x_user_id)
    row.update(require_fields(body, ("review_note", "expiry_date")))
    logger.info("document_updated id=%s", document_id)
    return select(row, EDIT_FIELDS)


@app.delete("/identity/documents/{document_id}")
def remove(document_id: int, x_user_id: str | None = Header(None)):
    find(document_id, x_user_id)
    _store.pop(document_id)
    logger.info("document_deleted id=%s", document_id)
    return {"deleted": True}


@app.get("/admin/identity/documents")
def queue():
    return [row.copy() for row in _store.values()]
