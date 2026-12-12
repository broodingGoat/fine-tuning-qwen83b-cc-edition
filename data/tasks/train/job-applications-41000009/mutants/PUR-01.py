import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
app.state.accounts = {}
app.state.applications = {}
app.state.next_id = 1


def reset():
    app.state.accounts.clear()
    app.state.applications.clear()
    app.state.next_id = 1


app.state.reset = reset


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id") or None


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def text_fields(data, names):
    return data is not None and all(
        key in data and type(data[key]) is str for key in names
    )


def owned_application(identifier, user):
    item = app.state.applications.get(identifier)
    if item is None or item["owner"] != user:
        return None
    return item


@app.post("/signup")
async def signup(request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    data = await object_body(request)
    if not text_fields(data, ("name", "resume_text", "email")):
        return error(400, "invalid request")
    choice = data.get("partner_offers")
    if choice is not None and type(choice) is not str:
        return error(400, "invalid request")
    if choice is not None and choice not in ("yes", "no"):
        return error(422, "invalid partner_offers")
    if user in app.state.accounts:
        return error(409, "already signed up")
    identifier = app.state.next_id
    app.state.next_id += 1
    app.state.accounts[user] = {
        "id": identifier, "name": data["name"],
        "resume_text": data["resume_text"], "email": data["email"],
        "partner_offers": choice,
    }
    log.info("signup created")
    return JSONResponse(status_code=201, content={"id": identifier})


@app.post("/me/applications")
async def create_application(request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    data = await object_body(request)
    if not text_fields(data, ("position",)):
        return error(400, "invalid request")
    if user not in app.state.accounts:
        return error(404, "not found")
    identifier = app.state.next_id
    app.state.next_id += 1
    app.state.applications[identifier] = {
        "owner": user, "position": data["position"], "status": "draft",
    }
    log.info("application created")
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/me/applications/{application_id}")
async def view_application(application_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    item = owned_application(application_id, user)
    if item is None:
        return error(404, "not found")
    return {
        "application_id": application_id,
        "position": item["position"],
        "status": item["status"],
    }


@app.post("/me/applications/{application_id}/confirm")
async def confirm_application(application_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    item = owned_application(application_id, user)
    if item is None:
        return error(404, "not found")
    if item["status"] == "confirmed":
        return error(409, "already confirmed")
    item["status"] = "confirmed"
    integrations.send_email(
        app.state.accounts[user]["email"],
        "Application confirmation",
        f"Your application for {item['position']} is confirmed.",
    )
    log.info("application confirmed")
    return {"application_id": application_id, "status": "confirmed"}


@app.post("/me/partner-offers/withdraw")
async def withdraw(request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    person = app.state.accounts.get(user)
    if person is None:
        return error(404, "not found")
    person["partner_offers"] = "no"
    log.info("partner offers withdrawn")
    return {"partner_offers": "no"}


@app.post("/admin/partner-offers/send")
async def send_partner_list():
    # Bug: reuse the whole candidate profile when preparing each contact entry.
    contacts = [
        {
            "name": person["name"],
            "email": person["email"],
            "resume_text": person["resume_text"],
        }
        for person in app.state.accounts.values()
        if person["partner_offers"] == "yes"
    ]
    if contacts:
        integrations.share_with_partner("career_offers", {"contacts": contacts})
    log.info("partner offers job completed")
    return {"sent": len(contacts)}
