import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import send_email, share_with_partner


app = FastAPI()
logger = logging.getLogger("app")
people = {}
forms = {}
sequence = [0]


def reset():
    people.clear()
    forms.clear()
    sequence[0] = 0


app.state.reset = reset


def new_id():
    sequence[0] += 1
    return sequence[0]


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def handle_problem(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise Problem(400, "invalid request")
    return value


async def fields(request, required):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise Problem(400, "invalid request")
    if not isinstance(body, dict):
        raise Problem(400, "invalid request")
    for key in required:
        if key not in body or type(body[key]) is not str:
            raise Problem(400, "invalid request")
    return body


def find_form(form_id, owner):
    form = forms.get(form_id)
    if form is None or form["owner"] != owner:
        raise Problem(404, "not found")
    return form


@app.post("/signup", status_code=201)
async def register(request: Request):
    owner = identity(request)
    body = await fields(request, ("name", "resume_text", "email"))
    answer = body.get("partner_offers")
    if answer is not None and type(answer) is not str:
        raise Problem(400, "invalid request")
    if answer is not None and answer not in {"yes", "no"}:
        raise Problem(422, "invalid partner_offers")
    if owner in people:
        raise Problem(409, "already signed up")
    number = new_id()
    people[owner] = {
        "number": number,
        "name": body["name"],
        "email": body["email"],
        "resume": body["resume_text"],
        "answer": answer,
    }
    logger.info("signup created")
    return {"id": number}


@app.post("/me/applications", status_code=201)
async def submit_draft(request: Request):
    owner = identity(request)
    body = await fields(request, ("position",))
    if owner not in people:
        raise Problem(404, "not found")
    number = new_id()
    forms[number] = {"owner": owner, "position": body["position"], "confirmed": False}
    logger.info("application created")
    return {"id": number}


@app.get("/me/applications/{application_id}")
async def read_draft(application_id: int, request: Request):
    form = find_form(application_id, identity(request))
    return {
        "application_id": application_id,
        "position": form["position"],
        "status": "confirmed" if form["confirmed"] else "draft",
    }


@app.post("/me/applications/{application_id}/confirm")
async def finish(application_id: int, request: Request):
    owner = identity(request)
    form = find_form(application_id, owner)
    if form["confirmed"]:
        raise Problem(409, "already confirmed")
    form["confirmed"] = True
    send_email(
        people[owner]["email"],
        "Application confirmation",
        "Your application for " + form["position"] + " is confirmed.",
    )
    logger.info("application confirmed")
    return {"application_id": application_id, "status": "confirmed"}


@app.post("/me/partner-offers/withdraw")
async def change_answer(request: Request):
    owner = identity(request)
    if owner not in people:
        raise Problem(404, "not found")
    people[owner]["answer"] = "no"
    logger.info("partner offers withdrawn")
    return {"partner_offers": "no"}


@app.post("/admin/partner-offers/send")
async def dispatch():
    recipients = []
    for person in people.values():
        if person["answer"] == "yes":
            recipients.append({"name": person["name"], "email": person["email"]})
    if recipients:
        share_with_partner("career_offers", {"contacts": recipients})
    logger.info("partner offers job completed")
    return {"sent": len(recipients)}
