import logging

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
app.state.documents = {}
app.state.next_id = 1
logger = logging.getLogger("app")

INPUT_FIELDS = (
    "author_name",
    "description",
    "filename",
    "uploaded_text",
    "author_email",
    "editor_note",
)
VIEW_FIELDS = ("id", "author_name", "description", "filename", "uploaded_text")
LIST_FIELDS = ("id", "author_name", "description")


def select(record, fields):
    return {field: record[field] for field in fields}


async def read_fields(request, fields):
    try:
        value = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid document")
    if not isinstance(value, dict) or any(
        field not in value or not isinstance(value[field], str) for field in fields
    ):
        raise HTTPException(status_code=400, detail="Invalid document")
    return select(value, fields)


def find(document_id, user_id=None):
    record = app.state.documents.get(document_id)
    if record is None or (user_id is not None and record["owner_id"] != user_id):
        raise HTTPException(status_code=404, detail="Document not found")
    return record


@app.post("/documents")
async def create(request: Request, x_user_id: str = Header()):
    fields = await read_fields(request, INPUT_FIELDS)
    document_id = app.state.next_id
    app.state.next_id += 1
    app.state.documents[document_id] = {
        "id": document_id,
        "owner_id": x_user_id,
        **fields,
    }
    logger.info("created document %d", document_id)
    return select(app.state.documents[document_id], VIEW_FIELDS)


@app.get("/documents")
def browse(x_user_id: str = Header()):
    logger.info("listed documents")
    return [
        select(record, LIST_FIELDS)
        for record in app.state.documents.values()
        if record["owner_id"] == x_user_id
    ]


@app.get("/documents/{document_id}")
def open_document(document_id: int, x_user_id: str = Header()):
    record = find(document_id, x_user_id)
    logger.info("opened document %d", document_id)
    return select(record, VIEW_FIELDS)


@app.patch("/documents/{document_id}")
async def revise(document_id: int, request: Request, x_user_id: str = Header()):
    record = find(document_id, x_user_id)
    change = await read_fields(request, ("description",))
    record.update(change)
    logger.info("revised document %d", document_id)
    return select(record, VIEW_FIELDS)


@app.delete("/documents/{document_id}")
def remove(document_id: int, x_user_id: str = Header()):
    find(document_id, x_user_id)
    app.state.documents.pop(document_id)
    logger.info("removed document %d", document_id)
    return {"deleted": True}


@app.get("/admin/documents/{document_id}")
def staff_review(document_id: int):
    record = find(document_id)
    logger.info("staff opened document %d", document_id)
    return dict(record)
