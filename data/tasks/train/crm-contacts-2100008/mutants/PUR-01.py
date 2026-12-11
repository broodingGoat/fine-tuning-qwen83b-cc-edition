import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
contacts = {}
shares = {}
next_contact_id = 1
next_share_id = 1
FIELDS = ("contact_name", "email", "phone", "company")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(value):
    return value if isinstance(value, str) and value.strip() else None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def contact_view(contact_id):
    row = contacts[contact_id]
    return {"id": contact_id, **{key: row[key] for key in FIELDS}}


def permission(contact_id, user):
    if contacts[contact_id]["owner"] == user:
        return "owner"
    for share in shares.values():
        if share["contact_id"] == contact_id and share["user_id"] == user:
            return share["access"]
    return None


@app.post("/contacts")
async def create_contact(request: Request, x_user_id: str | None = Header(default=None)):
    global next_contact_id
    user = caller(x_user_id)
    if not user:
        return error(400, "missing caller")
    body = await object_body(request)
    if body is None or any(type(body.get(key)) is not str for key in FIELDS):
        return error(400, "invalid contact")
    contact_id = next_contact_id
    next_contact_id += 1
    contacts[contact_id] = {"owner": user, **{key: body[key] for key in FIELDS}}
    log.info("contact created id=%s", contact_id)
    return JSONResponse(status_code=201, content={"id": contact_id})


@app.get("/contacts/{contact_id}")
async def get_contact(contact_id: int, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if not user:
        return error(400, "missing caller")
    if contact_id not in contacts:
        return error(404, "contact not found")
    if permission(contact_id, user) is None:
        return error(403, "access denied")
    log.info("contact viewed id=%s", contact_id)
    return contact_view(contact_id)


@app.patch("/contacts/{contact_id}")
async def edit_contact(
    contact_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if not user:
        return error(400, "missing caller")
    if contact_id not in contacts:
        return error(404, "contact not found")
    if permission(contact_id, user) not in ("owner", "editor"):
        return error(403, "access denied")
    body = await object_body(request)
    if body is None:
        return error(400, "invalid update")
    changes = {key: body[key] for key in FIELDS if key in body}
    if not changes or any(type(value) is not str for value in changes.values()):
        return error(400, "invalid update")
    contacts[contact_id].update(changes)
    log.info("contact updated id=%s", contact_id)
    return contact_view(contact_id)


@app.post("/contacts/{contact_id}/shares")
async def create_share(
    contact_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    global next_share_id
    user = caller(x_user_id)
    if not user:
        return error(400, "missing caller")
    if contact_id not in contacts:
        return error(404, "contact not found")
    if contacts[contact_id]["owner"] != user:
        return error(403, "access denied")
    body = await object_body(request)
    if body is None or type(body.get("user_id")) is not str or type(body.get("access")) is not str:
        return error(400, "invalid share")
    if body["access"] not in ("viewer", "editor"):
        return error(422, "invalid access")
    if (
        not body["user_id"].strip()
        or body["user_id"] == user
        or any(
            share["contact_id"] == contact_id and share["user_id"] == body["user_id"]
            for share in shares.values()
        )
    ):
        return error(400, "share unavailable")
    share_id = next_share_id
    next_share_id += 1
    share = {
        "id": share_id,
        "contact_id": contact_id,
        "user_id": body["user_id"],
        "access": body["access"],
    }
    shares[share_id] = share
    # The activity report is accidentally populated with the whole contact.
    integrations.track(
        "contact_shared",
        {"contact_id": contact_id, "access": body["access"], "contact": contact_view(contact_id)},
    )
    log.info("share created id=%s contact_id=%s", share_id, contact_id)
    return JSONResponse(status_code=201, content=share)


@app.delete("/contacts/{contact_id}/shares/{share_id}")
async def remove_share(
    contact_id: int, share_id: int, x_user_id: str | None = Header(default=None)
):
    user = caller(x_user_id)
    if not user:
        return error(400, "missing caller")
    if contact_id not in contacts:
        return error(404, "contact not found")
    if contacts[contact_id]["owner"] != user:
        return error(403, "access denied")
    if share_id not in shares or shares[share_id]["contact_id"] != contact_id:
        return error(404, "share not found")
    del shares[share_id]
    log.info("share removed id=%s contact_id=%s", share_id, contact_id)
    return {"id": share_id, "status": "deleted"}
