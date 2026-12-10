import itertools
import logging

from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
FIELD_NAMES = (
    "employee_legal_name",
    "tax_id_number",
    "payroll_routing_number",
    "payroll_account_number",
    "home_street",
    "home_city",
    "home_postal_code",
    "onboarding_contact_email",
    "emergency_contact_phone",
)
forms = {}
next_id = itertools.count(1)


def caller(x_user_id):
    if not x_user_id or not x_user_id.strip():
        raise HTTPException(401, "X-User-Id required")
    return x_user_id


def checked_fields(payload):
    if not isinstance(payload, dict) or any(
        key not in FIELD_NAMES or not isinstance(value, str) or not value.strip()
        for key, value in payload.items()
    ):
        return None
    return payload


def invalid():
    return JSONResponse(status_code=400, content={"error": "invalid form fields"})


def owned(form_id, user_id):
    form = forms.get(form_id)
    if form is None or form["owner"] != user_id:
        logger.info("form unavailable id=%s", form_id)
        raise HTTPException(404, "Form not found")
    return form


def missing(form):
    return [name for name in FIELD_NAMES if name not in form["fields"]]


@app.post("/forms")
def new_form(payload: dict = Body(...), x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    values = checked_fields(payload)
    if values is None:
        return invalid()
    form_id = next(next_id)
    forms[form_id] = {"owner": user_id, "state": "draft", "fields": dict(values)}
    logger.info("form created id=%s", form_id)
    return {"form_id": form_id, "state": "draft"}


@app.get("/forms/{form_id}")
def view_form(form_id: int, x_user_id: str | None = Header(default=None)):
    form = owned(form_id, caller(x_user_id))
    logger.info("form viewed id=%s", form_id)
    return {"form_id": form_id, "state": form["state"], "fields": dict(form["fields"])}


@app.get("/forms/{form_id}/status")
def progress(form_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    form = forms.get(form_id)
    if form is None:
        raise HTTPException(404, "Form not found")
    logger.info("form status checked id=%s", form_id)
    return {"form_id": form_id, "state": form["state"], "missing_fields": missing(form)}


@app.patch("/forms/{form_id}")
def edit_form(
    form_id: int,
    payload: dict = Body(...),
    x_user_id: str | None = Header(default=None),
):
    form = owned(form_id, caller(x_user_id))
    if form["state"] != "draft":
        return JSONResponse(status_code=409, content={"error": "form is already submitted"})
    values = checked_fields(payload)
    if values is None:
        return invalid()
    form["fields"].update(values)
    logger.info("form updated id=%s", form_id)
    return {"form_id": form_id, "state": "draft", "saved_fields": list(values)}


@app.post("/forms/{form_id}/submit")
def submit_form(
    form_id: int,
    payload: dict = Body(...),
    x_user_id: str | None = Header(default=None),
):
    form = owned(form_id, caller(x_user_id))
    if form["state"] != "draft":
        return JSONResponse(status_code=409, content={"error": "form is already submitted"})
    if payload != {}:
        return invalid()
    absent = missing(form)
    if absent:
        logger.info("form submission incomplete id=%s", form_id)
        return JSONResponse(
            status_code=422, content={"error": "incomplete", "missing_fields": absent}
        )
    form["state"] = "submitted"
    logger.info("form submitted id=%s", form_id)
    return {"form_id": form_id, "state": "submitted"}
