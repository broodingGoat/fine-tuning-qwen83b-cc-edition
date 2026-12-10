import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
notebooks = {}
sequence = 0


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def identity(header):
    if not header:
        raise HTTPException(401, "Authentication required")
    return header


def account(header):
    user = identity(header)
    if user not in profiles:
        raise HTTPException(403, "Unavailable")
    return user


def find(header, number):
    user = account(header)
    item = notebooks.get(number)
    if item is None or item["owner"] != user:
        raise HTTPException(404, "Not found")
    return item


def display(item, include_text=True):
    fields = ("id", "title", "starred")
    result = {field: item[field] for field in fields}
    if include_text:
        result["text"] = item["text"]
    return result


async def fields(request, required):
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError()
        if any(key not in payload for key in required):
            raise ValueError()
        return payload
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid request")


def title_fields(payload):
    if (
        not isinstance(payload["title"], str)
        or not payload["title"].strip()
        or not isinstance(payload["text"], str)
    ):
        raise HTTPException(400, "Invalid title")


@app.post("/me")
async def save_profile(request: Request, x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    payload = await fields(request, ("email", "display_name"))
    if not all(isinstance(payload[key], str) for key in ("email", "display_name")):
        raise HTTPException(400, "Invalid request")
    profiles[user] = {
        "email": payload["email"],
        "display_name": payload["display_name"],
    }
    logger.info("profile saved")
    return profiles[user].copy()


@app.get("/me")
def read_profile(x_user_id: str | None = Header(None)):
    return profiles[account(x_user_id)].copy()


@app.post("/notes")
async def add_note(request: Request, x_user_id: str | None = Header(None)):
    global sequence
    user = account(x_user_id)
    payload = await fields(request, ("title", "text"))
    title_fields(payload)
    sequence += 1
    item = dict(
        id=sequence,
        owner=user,
        title=payload["title"],
        text=payload["text"],
        starred=False,
    )
    notebooks[sequence] = item
    logger.info("note created")
    return display(item)


@app.get("/notes")
def browse_notes(x_user_id: str | None = Header(None)):
    user = account(x_user_id)
    return {
        "notes": [
            display(item, include_text=False)
            for item in notebooks.values()
            if item["owner"] == user
        ]
    }


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(None)):
    return display(find(x_user_id, note_id))


@app.patch("/notes/{note_id}")
async def revise_note(
    note_id: int, request: Request, x_user_id: str | None = Header(None)
):
    item = find(x_user_id, note_id)
    payload = await fields(request, ("title", "text"))
    title_fields(payload)
    item.update(title=payload["title"], text=payload["text"])
    logger.info("note edited")
    return display(item)


@app.post("/notes/{note_id}/star")
async def change_star(
    note_id: int, request: Request, x_user_id: str | None = Header(None)
):
    item = find(x_user_id, note_id)
    payload = await fields(request, ("starred",))
    if type(payload["starred"]) is not bool:
        raise HTTPException(400, "Invalid request")
    item["starred"] = payload["starred"]
    logger.info("note star changed")
    return display(item, include_text=False)


@app.delete("/notes/{note_id}")
def remove_note(note_id: int, x_user_id: str | None = Header(None)):
    find(x_user_id, note_id)
    del notebooks[note_id]
    logger.info("note deleted")
    return {"deleted": True}
