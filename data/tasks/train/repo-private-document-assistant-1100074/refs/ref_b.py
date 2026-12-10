import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
archive = {}
next_document = 1
next_excerpt = 1


class Passage(BaseModel):
    heading: str
    text: str


class Upload(BaseModel):
    owner_id: str
    title: str
    overview: str
    document_text: str
    contact_email: str
    callback_phone: str
    intake_notes: str
    excerpts: list[Passage]


def owned_document(number: int, caller: str):
    entry = archive.get(number)
    if entry is None or entry["owner"] != caller:
        raise HTTPException(404, "Not found")
    return entry


def find_passage(number: int, caller: str):
    for doc_number, entry in archive.items():
        passage = entry["passages"].get(number)
        if passage is not None:
            if entry["owner"] != caller:
                raise HTTPException(404, "Not found")
            return doc_number, passage
    raise HTTPException(404, "Not found")


def passage_response(doc_number, number, passage):
    return {
        "id": number,
        "document_id": doc_number,
        "heading": passage["heading"],
        "text": passage["text"],
    }


@app.post("/admin/documents", status_code=201)
def add_document(upload: Upload):
    global next_document, next_excerpt
    number = next_document
    next_document += 1

    passage_map = {}
    ids = []
    for passage in upload.excerpts:
        passage_number = next_excerpt
        next_excerpt += 1
        passage_map[passage_number] = passage.model_dump()
        ids.append(passage_number)

    archive[number] = {
        "owner": upload.owner_id,
        "title": upload.title,
        "overview": upload.overview,
        "original": upload.document_text,
        "intake": {
            "contact_email": upload.contact_email,
            "callback_phone": upload.callback_phone,
            "intake_notes": upload.intake_notes,
        },
        "passages": passage_map,
    }
    logger.info("uploaded document %d", number)
    return {"document_id": number, "excerpt_ids": ids}


@app.get("/documents")
def browse(x_user_id: str = Header()):
    logger.info("listed documents")
    return {
        "documents": [
            {"id": number, "title": item["title"]}
            for number, item in archive.items()
            if item["owner"] == x_user_id
        ]
    }


@app.get("/documents/{document_id}")
def document(document_id: int, x_user_id: str = Header()):
    entry = owned_document(document_id, x_user_id)
    logger.info("viewed document %d", document_id)
    return {
        "id": document_id,
        "title": entry["title"],
        "overview": entry["overview"],
    }


@app.get("/documents/{document_id}/excerpts")
def document_passages(document_id: int, x_user_id: str = Header()):
    entry = owned_document(document_id, x_user_id)
    logger.info("listed excerpts for document %d", document_id)
    return {
        "excerpts": [
            {"id": number, "heading": passage["heading"]}
            for number, passage in entry["passages"].items()
        ]
    }


@app.get("/excerpts/{excerpt_id}")
def passage(excerpt_id: int, x_user_id: str = Header()):
    document_id, entry = find_passage(excerpt_id, x_user_id)
    logger.info("viewed excerpt %d", excerpt_id)
    return passage_response(document_id, excerpt_id, entry)


@app.patch("/excerpts/{excerpt_id}")
def revise_passage(
    excerpt_id: int, changes: Passage, x_user_id: str = Header()
):
    document_id, entry = find_passage(excerpt_id, x_user_id)
    entry.update(changes.model_dump())
    logger.info("edited excerpt %d", excerpt_id)
    return passage_response(document_id, excerpt_id, entry)
