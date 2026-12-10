import logging
import secrets

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")
accounts: dict[str, dict] = {}
documents: dict[str, dict] = {}


def active_user(identity):
    person = accounts.get(identity) if identity else None
    if person is None:
        raise HTTPException(status_code=401, detail="Unknown account")
    return person


def author_note(identity, note_id):
    active_user(identity)
    document = documents.get(note_id)
    if document is None or document["author"] != identity:
        raise HTTPException(status_code=404, detail="Note not found")
    return document


def full_note(document):
    return {
        "note_id": document["id"],
        "title": document["title"],
        "body": document["body"],
        "share_caption": document["share_caption"],
    }


@app.post("/admin/users")
def register(payload: dict = Body(...)):
    identity = payload["user_id"]
    if identity in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[identity] = {
        key: payload[key]
        for key in (
            "user_id",
            "username",
            "profile_picture_url",
            "recovery_email",
            "contact_phone",
            "birth_date",
        )
    }
    logger.info("account_created")
    return {"user_id": identity}


@app.get("/settings")
def settings(x_user_id: str | None = Header(None)):
    person = active_user(x_user_id)
    return {
        "username": person["username"],
        "profile_picture_url": person["profile_picture_url"],
    }


@app.patch("/settings")
def edit_settings(payload: dict = Body(...), x_user_id: str | None = Header(None)):
    person = active_user(x_user_id)
    for key in ("username", "profile_picture_url"):
        person[key] = payload[key]
    logger.info("settings_updated")
    return {
        "username": person["username"],
        "profile_picture_url": person["profile_picture_url"],
    }


@app.post("/notes")
def write_note(payload: dict = Body(...), x_user_id: str | None = Header(None)):
    active_user(x_user_id)
    note_id = secrets.token_hex(16)
    documents[note_id] = {
        "id": note_id,
        "author": x_user_id,
        "title": payload["title"],
        "body": payload["body"],
        "share_caption": payload["share_caption"],
    }
    logger.info("note_created id=%s", note_id)
    return {"note_id": note_id, "title": payload["title"]}


@app.get("/notes")
def index(x_user_id: str | None = Header(None)):
    active_user(x_user_id)
    return {
        "notes": [
            {"note_id": document["id"], "title": document["title"]}
            for document in documents.values()
            if document["author"] == x_user_id
        ]
    }


@app.get("/notes/{note_id}")
def read_note(note_id: str, x_user_id: str | None = Header(None)):
    return full_note(author_note(x_user_id, note_id))


@app.patch("/notes/{note_id}")
def revise_note(
    note_id: str, payload: dict = Body(...), x_user_id: str | None = Header(None)
):
    document = author_note(x_user_id, note_id)
    for key in ("title", "body", "share_caption"):
        if key in payload:
            document[key] = payload[key]
    logger.info("note_updated id=%s", note_id)
    return full_note(document)


@app.get("/notes/{note_id}/share-preview")
def preview(note_id: str, x_user_id: str | None = Header(None)):
    document = author_note(x_user_id, note_id)
    person = accounts[x_user_id]
    return {
        "note_id": document["id"],
        "title": document["title"],
        "share_caption": document["share_caption"],
        "username": person["username"],
        "profile_picture_url": person["profile_picture_url"],
    }
