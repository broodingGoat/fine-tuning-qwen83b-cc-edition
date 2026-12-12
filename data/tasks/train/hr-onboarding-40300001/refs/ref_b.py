import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")

FORM_KEYS = (
    "name", "ssn", "bank_account", "home_address", "work_email",
    "emergency_contact_phone", "start_date", "onboarding_notes", "payroll_cycle",
)


class FormStore:
    def __init__(self):
        self.records = {}
        self.ids = itertools.count(1)
        self.check_ids = itertools.count(1)

    def new(self, user, values):
        number = next(self.ids)
        self.records[number] = {
            "id": number, "user_id": user,
            **{key: values[key] for key in FORM_KEYS},
            "state": "draft", "checks": [], "sent_to": [],
        }
        return number

    def find(self, number, user):
        result = self.records.get(number)
        if result is None or result["user_id"] != user:
            return None
        return result

    def export(self, user):
        return [
            {**entry, "checks": [dict(c) for c in entry["checks"]],
             "sent_to": entry["sent_to"][:]}
            for entry in self.records.values() if entry["user_id"] == user
        ]


store = FormStore()


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


def identity(request):
    return request.headers.get("X-User-Id") or None


async def json_object(request):
    try:
        obj = await request.json()
    except Exception:
        return None
    return obj if type(obj) is dict else None


def strings(obj, keys):
    return obj is not None and all(key in obj and type(obj[key]) is str for key in keys)


@app.post("/forms")
async def create(request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "invalid request")
    body = await json_object(request)
    if not strings(body, FORM_KEYS):
        return failure(400, "invalid request")
    if body["payroll_cycle"] not in {"weekly", "monthly"}:
        return failure(422, "invalid payroll_cycle")
    number = store.new(user, body)
    logger.info("form created %d", number)
    return JSONResponse({"id": number}, status_code=201)


@app.post("/forms/{id}/checks")
async def add(id: int, request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "invalid request")
    body = await json_object(request)
    if not strings(body, ("item", "comment")):
        return failure(400, "invalid request")
    form = store.find(id, user)
    if form is None:
        return failure(404, "form not found")
    if form["state"] == "submitted":
        return failure(400, "form already submitted")
    number = next(store.check_ids)
    form["checks"].append({
        "check_id": number, "item": body["item"], "comment": body["comment"],
    })
    logger.info("check added %d %d", id, number)
    return JSONResponse({"check_id": number}, status_code=201)


@app.post("/forms/{id}/submit")
async def submit(id: int, request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "invalid request")
    if await json_object(request) != {}:
        return failure(400, "invalid request")
    form = store.find(id, user)
    if form is None:
        return failure(404, "form not found")
    if form["state"] == "submitted":
        return failure(400, "form already submitted")
    if len(form["checks"]) == 0:
        return failure(400, "check required")
    integrations.send_email(
        to=form["work_email"],
        subject="Onboarding form submitted",
        body="Your onboarding form has been submitted.",
    )
    form["state"] = "submitted"
    form["sent_to"].append("email")
    logger.info("form submitted %d submitted", id)
    return {"id": id, "state": "submitted"}


@app.get("/me/data")
async def export(request: Request):
    user = identity(request)
    if user is None:
        return failure(400, "invalid request")
    return {"forms": store.export(user)}
