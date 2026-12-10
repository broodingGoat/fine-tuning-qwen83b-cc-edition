import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")


class MemberForm(BaseModel):
    member_id: str
    display_name: str
    email: str
    phone: str
    status: str


class NoteForm(BaseModel):
    title: str
    body: str


class ReaderForm(BaseModel):
    member_id: str


class FileForm(BaseModel):
    filename: str
    caption: str
    content: str


@dataclass
class Note:
    note_id: str
    owner_id: str
    title: str
    body: str
    readers: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)


class Notebook:
    def __init__(self):
        self.people = {}
        self.pages = {}
        self.files = {}

    def active(self, identity):
        if identity is None:
            raise HTTPException(status_code=401, detail="Member identity required")
        person = self.people.get(identity)
        if person is None:
            raise HTTPException(status_code=404, detail="Member not found")
        if person.status != "active":
            raise HTTPException(status_code=403, detail="Membership inactive")
        return identity

    def page(self, page_id, identity, write=False):
        identity = self.active(identity)
        page = self.pages.get(page_id)
        if page is None:
            raise HTTPException(status_code=404, detail="Note not found")
        if page.owner_id != identity and (write or identity not in page.readers):
            raise HTTPException(status_code=403, detail="Action not available")
        return page

    def present(self, page):
        return {
            "note_id": page.note_id,
            "owner_id": page.owner_id,
            "title": page.title,
            "body": page.body,
            "shared_with": page.readers.copy(),
            "attachments": [
                {
                    "attachment_id": file_id,
                    "filename": self.files[file_id]["filename"],
                    "caption": self.files[file_id]["caption"],
                }
                for file_id in page.files
            ],
        }


store = Notebook()


@app.post("/admin/members")
def save_member(form: MemberForm):
    if form.status not in {"active", "paused"}:
        raise HTTPException(status_code=400, detail="Invalid status")
    store.people[form.member_id] = form
    events.info("membership saved")
    return {"member_id": form.member_id, "status": form.status}


@app.post("/notes")
def new_page(form: NoteForm, x_user_id: str | None = Header(default=None)):
    identity = store.active(x_user_id)
    page = Note(uuid4().hex, identity, form.title, form.body)
    store.pages[page.note_id] = page
    events.info("note created")
    return store.present(page)


@app.get("/notes")
def all_visible(x_user_id: str | None = Header(default=None)):
    identity = store.active(x_user_id)
    return {
        "notes": [
            store.present(page)
            for page in store.pages.values()
            if identity == page.owner_id or identity in page.readers
        ]
    }


@app.get("/notes/{note_id}")
def show_page(note_id: str, x_user_id: str | None = Header(default=None)):
    return store.present(store.page(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def revise_page(
    note_id: str, form: NoteForm, x_user_id: str | None = Header(default=None)
):
    page = store.page(note_id, x_user_id, write=True)
    page.title = form.title
    page.body = form.body
    events.info("note edited")
    return store.present(page)


@app.post("/notes/{note_id}/shares")
def add_reader(
    note_id: str, form: ReaderForm, x_user_id: str | None = Header(default=None)
):
    page = store.page(note_id, x_user_id, write=True)
    person = store.people.get(form.member_id)
    if person is None or person.status != "active":
        raise HTTPException(status_code=400, detail="Active member required")
    if form.member_id not in page.readers:
        page.readers.append(form.member_id)
    events.info("note shared")
    return {"note_id": page.note_id, "shared_with": page.readers.copy()}


@app.post("/notes/{note_id}/attachments")
def add_file(
    note_id: str, form: FileForm, x_user_id: str | None = Header(default=None)
):
    page = store.page(note_id, x_user_id, write=True)
    file_id = uuid4().hex
    result = {
        "attachment_id": file_id,
        "note_id": page.note_id,
        "filename": form.filename,
        "caption": form.caption,
        "content": form.content,
    }
    store.files[file_id] = result
    page.files.append(file_id)
    events.info("attachment added")
    return result


@app.get("/attachments/{attachment_id}")
def show_file(
    attachment_id: str, x_user_id: str | None = Header(default=None)
):
    item = store.files.get(attachment_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    store.page(item["note_id"], x_user_id)
    return item.copy()
