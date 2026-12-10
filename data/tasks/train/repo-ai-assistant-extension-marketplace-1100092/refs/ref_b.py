import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
members: dict[str, dict] = {}
extensions: dict[int, dict] = {}
next_id = 1


class AccountForm(BaseModel):
    display_name: str
    contact_email: str
    support_phone: str


class SetupForm(BaseModel):
    provider: str
    label: str
    workspace_slug: str
    credential_token: str
    billing_contact_email: str
    recovery_phone: str
    setup_note: str


class EditForm(BaseModel):
    label: str
    setup_note: str


class Command(BaseModel):
    pass


def identity(header: str | None) -> str:
    if header is None or not header.strip():
        raise HTTPException(status_code=401, detail="User header required")
    return header


def require_member(uid: str):
    member = members.get(uid)
    if member is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return member


def owned_extension(cid: int, uid: str):
    record = extensions.get(cid)
    if not record or record["owner"] != uid:
        raise HTTPException(status_code=404, detail="Connection not found")
    return record


def card(record):
    return {
        "id": record["id"],
        "provider": record["provider"],
        "label": record["label"],
        "workspace_slug": record["workspace_slug"],
        "installation_status": record["installation_status"],
    }


def installation(record):
    return {"id": record["id"], "installation_status": record["installation_status"]}


@app.post("/account")
def put_account(form: AccountForm, x_user_id: str | None = Header(None)):
    uid = identity(x_user_id)
    members[uid] = {
        "display_name": form.display_name,
        "contact_email": form.contact_email,
        "support_phone": form.support_phone,
    }
    logger.info("account updated")
    return {"display_name": form.display_name, "contact_email": form.contact_email}


@app.get("/account")
def get_account(x_user_id: str | None = Header(None)):
    member = require_member(identity(x_user_id))
    return {
        "display_name": member["display_name"],
        "contact_email": member["contact_email"],
    }


@app.post("/connections")
def add_connection(form: SetupForm, x_user_id: str | None = Header(None)):
    global next_id
    uid = identity(x_user_id)
    require_member(uid)
    cid = next_id
    next_id += 1
    record = form.model_dump()
    record.update(id=cid, owner=uid, installation_status="draft")
    extensions[cid] = record
    logger.info("configuration created id=%d", cid)
    return card(record)


@app.get("/connections")
def connections_for_user(x_user_id: str | None = Header(None)):
    uid = identity(x_user_id)
    require_member(uid)
    return {"items": [card(r) for r in extensions.values() if r["owner"] == uid]}


@app.get("/connections/{cid}")
def connection_card(cid: int, x_user_id: str | None = Header(None)):
    return card(owned_extension(cid, identity(x_user_id)))


@app.get("/connections/{cid}/setup")
def connection_setup(cid: int, x_user_id: str | None = Header(None)):
    record = owned_extension(cid, identity(x_user_id))
    return {
        "workspace_slug": record["workspace_slug"],
        "credential_token": record["credential_token"],
        "billing_contact_email": record["billing_contact_email"],
        "recovery_phone": record["recovery_phone"],
        "setup_note": record["setup_note"],
    }


@app.patch("/connections/{cid}")
def change_connection(
    cid: int, form: EditForm, x_user_id: str | None = Header(None)
):
    record = owned_extension(cid, identity(x_user_id))
    record["label"] = form.label
    record["setup_note"] = form.setup_note
    logger.info("configuration updated id=%d", cid)
    return card(record)


@app.post("/connections/{cid}/install")
def install(
    cid: int, command: Command, x_user_id: str | None = Header(None)
):
    record = owned_extension(cid, identity(x_user_id))
    record["installation_status"] = "pending"
    logger.info("installation pending id=%d", cid)
    return installation(record)


@app.post("/admin/connections/{cid}/activate")
def staff_activate(cid: int, command: Command):
    record = extensions.get(cid)
    if record is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    record["installation_status"] = "active"
    logger.info("installation active id=%d", cid)
    return installation(record)
