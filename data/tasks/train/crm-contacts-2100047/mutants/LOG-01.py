import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
app.state.contacts = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def text_fields(data, fields):
    return data is not None and all(
        isinstance(data.get(field), str) and bool(data[field].strip())
        for field in fields
    )


def choice_error(data):
    if "offers_choice" not in data:
        return None
    value = data["offers_choice"]
    if not isinstance(value, str):
        return error(400, "invalid input")
    if value not in ("yes", "no"):
        return error(422, "invalid offers_choice")
    return None


def assigned(cid, user):
    row = app.state.contacts.get(cid)
    if not user or row is None or row["owner_user_id"] != user:
        return None
    return row


@app.post("/admin/contacts")
async def create(request: Request):
    data = await body(request)
    if not text_fields(data, ("owner_user_id", "name", "email", "phone", "company")):
        return error(400, "invalid input")
    problem = choice_error(data)
    if problem is not None:
        return problem

    cid = app.state.next_id
    app.state.next_id += 1
    app.state.contacts[cid] = {
        "owner_user_id": data["owner_user_id"],
        "name": data["name"],
        "email": data["email"],
        "phone": data["phone"],
        "company": data["company"],
        "offers_choice": data.get("offers_choice"),
    }
    log.info("contact created id=%s input=%s", cid, data)
    return {"id": cid}


@app.get("/contacts/{id}/offers-choice")
async def read_choice(id: int, x_user_id: str | None = Header(default=None)):
    row = assigned(id, x_user_id)
    if row is None:
        return error(404, "not found")
    log.info("offer choice read id=%s", id)
    return {"id": id, "offers_choice": row["offers_choice"]}


@app.patch("/contacts/{id}/offers-choice")
async def update_choice(
    id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    row = assigned(id, x_user_id)
    if row is None:
        return error(404, "not found")
    data = await body(request)
    if data is None or "offers_choice" not in data:
        return error(400, "invalid input")
    problem = choice_error(data)
    if problem is not None:
        return problem
    row["offers_choice"] = data["offers_choice"]
    log.info("offer choice updated id=%s", id)
    return {"id": id, "offers_choice": row["offers_choice"]}


@app.post("/admin/offers/share")
async def share(request: Request):
    data = await body(request)
    if not text_fields(data, ("partner",)):
        return error(400, "invalid input")
    recipients = [
        {"name": row["name"], "email": row["email"], "company": row["company"]}
        for row in app.state.contacts.values()
        if row["offers_choice"] == "yes"
    ]
    if not recipients:
        return error(400, "no eligible contacts")
    integrations.share_with_partner(data["partner"], {"contacts": recipients})
    log.info("offer list shared count=%s", len(recipients))
    return {"partner": data["partner"], "shared_count": len(recipients)}
