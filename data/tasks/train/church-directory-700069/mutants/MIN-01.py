import logging

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
app.state.entries = {}
app.state.next_id = 1


class Submission(BaseModel):
    name: str
    family_members: list[str]
    religion: str
    contact_email: str
    pastoral_note: str


@app.exception_handler(RequestValidationError)
async def invalid_submission(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid submission"})


def member_view(row):
    return {key: row[key] for key in ("id", "name", "family_members", "religion")}


def owned(ident, user):
    row = app.state.entries.get(ident)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Entry not found")
    return row


@app.post("/entries")
def add_entry(data: Submission, x_user_id: str = Header(...)):
    ident = app.state.next_id
    app.state.next_id += 1
    row = {"id": ident, "owner": x_user_id, **data.model_dump()}
    app.state.entries[ident] = row
    log.info("directory entry created: %d", ident)
    return member_view(row)


@app.get("/entries/{ident}")
def get_entry(ident: int, x_user_id: str = Header(...)):
    row = owned(ident, x_user_id)
    log.info("directory entry viewed: %d", ident)
    return {
        key: row[key] for key in (
            "id", "name", "family_members", "religion",
            "contact_email", "pastoral_note",
        )
    }


@app.delete("/entries/{ident}")
def delete_entry(ident: int, x_user_id: str = Header(...)):
    owned(ident, x_user_id)
    del app.state.entries[ident]
    log.info("directory entry removed: %d", ident)
    return {"deleted": True}


@app.get("/admin/entries")
def all_entries():
    log.info("directory staff list opened")
    fields = (
        "id", "name", "family_members", "religion",
        "contact_email", "pastoral_note",
    )
    return [
        {key: row[key] for key in fields}
        for row in app.state.entries.values()
    ]


@app.get("/admin/search")
def search(name: str = Query(...)):
    log.info("directory staff search performed")
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "contact_email": row["contact_email"],
        }
        for row in app.state.entries.values()
        if name.casefold() in row["name"].casefold()
    ]
