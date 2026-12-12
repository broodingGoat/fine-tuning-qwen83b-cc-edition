import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
forms = {}
next_form_id = 1
next_check_id = 1
FIELDS = (
    "name", "ssn", "bank_account", "home_address", "work_email",
    "emergency_contact_phone", "start_date", "onboarding_notes", "payroll_cycle",
)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


async def object_body(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def owned(form_id, user):
    record = forms.get(form_id)
    return record if record is not None and record["user_id"] == user else None


@app.post("/forms")
async def create_form(request: Request):
    global next_form_id
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    data = await object_body(request)
    if data is None or any(type(data.get(field)) is not str for field in FIELDS):
        return error(400, "invalid request")
    if data["payroll_cycle"] not in ("weekly", "monthly"):
        return error(422, "invalid payroll_cycle")
    form_id = next_form_id
    next_form_id += 1
    forms[form_id] = {
        "id": form_id, "user_id": user,
        **{field: data[field] for field in FIELDS},
        "state": "draft", "checks": [], "sent_to": [],
    }
    log.info("form created %s: %s", form_id, data)
    return JSONResponse(status_code=201, content={"id": form_id})


@app.post("/forms/{form_id}/checks")
async def add_check(form_id: int, request: Request):
    global next_check_id
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    data = await object_body(request)
    if data is None or type(data.get("item")) is not str or type(data.get("comment")) is not str:
        return error(400, "invalid request")
    record = owned(form_id, user)
    if record is None:
        return error(404, "form not found")
    if record["state"] != "draft":
        return error(400, "form already submitted")
    check_id = next_check_id
    next_check_id += 1
    record["checks"].append({
        "check_id": check_id, "item": data["item"], "comment": data["comment"],
    })
    log.info("check added %s %s", form_id, check_id)
    return JSONResponse(status_code=201, content={"check_id": check_id})


@app.post("/forms/{form_id}/submit")
async def submit_form(form_id: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    if await object_body(request) != {}:
        return error(400, "invalid request")
    record = owned(form_id, user)
    if record is None:
        return error(404, "form not found")
    if record["state"] != "draft":
        return error(400, "form already submitted")
    if not record["checks"]:
        return error(400, "check required")
    integrations.send_email(
        record["work_email"], "Onboarding form submitted",
        "Your onboarding form has been submitted.",
    )
    record["state"] = "submitted"
    record["sent_to"].append("email")
    log.info("form submitted %s submitted", form_id)
    return {"id": form_id, "state": "submitted"}


@app.get("/me/data")
async def my_data(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    return {"forms": [
        {**record, "checks": [dict(check) for check in record["checks"]],
         "sent_to": list(record["sent_to"])}
        for record in forms.values() if record["user_id"] == user
    ]}
