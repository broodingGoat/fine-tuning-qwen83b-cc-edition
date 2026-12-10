import logging

from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

app = FastAPI()
events = logging.getLogger("app")
REQUIRED = frozenset(
    (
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
)


class FormStore:
    def __init__(self):
        self.rows = {}
        self.sequence = 0

    def add(self, user, values):
        self.sequence += 1
        number = self.sequence
        self.rows[number] = {"user": user, "values": values.copy(), "submitted": False}
        return number

    def get_for(self, number, user):
        row = self.rows.get(number)
        if row is None or row["user"] != user:
            events.info("form lookup unavailable id=%s", number)
            raise HTTPException(404, "Form not found")
        return row


store = FormStore()


def identity(header):
    if not header or not header.strip():
        raise HTTPException(401, "X-User-Id required")
    return header


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def valid_values(body):
    return isinstance(body, dict) and all(
        name in REQUIRED and type(value) is str and bool(value.strip())
        for name, value in body.items()
    )


def state(row):
    return "submitted" if row["submitted"] else "draft"


def missing_names(row):
    return sorted(REQUIRED.difference(row["values"]))


@app.post("/forms")
def create(body: dict = Body(...), x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    if not valid_values(body):
        return error(400, "invalid form fields")
    number = store.add(user, body)
    events.info("created onboarding form %s", number)
    return {"form_id": number, "state": "draft"}


@app.get("/forms/{form_id}")
def read(form_id: int, x_user_id: str | None = Header(None)):
    row = store.get_for(form_id, identity(x_user_id))
    events.info("opened onboarding form %s", form_id)
    return {"form_id": form_id, "state": state(row), "fields": row["values"].copy()}


@app.get("/forms/{form_id}/status")
def status(form_id: int, x_user_id: str | None = Header(None)):
    row = store.get_for(form_id, identity(x_user_id))
    events.info("checked onboarding progress %s", form_id)
    return {"form_id": form_id, "state": state(row), "missing_fields": missing_names(row)}


@app.patch("/forms/{form_id}")
def save(form_id: int, body: dict = Body(...), x_user_id: str | None = Header(None)):
    row = store.get_for(form_id, identity(x_user_id))
    if row["submitted"]:
        return error(409, "form is already submitted")
    if not valid_values(body):
        return error(400, "invalid form fields")
    row["values"].update(body)
    events.info("saved onboarding form %s", form_id)
    return {"form_id": form_id, "state": "draft", "saved_fields": sorted(body)}


@app.post("/forms/{form_id}/submit")
def finish(form_id: int, body: dict = Body(...), x_user_id: str | None = Header(None)):
    row = store.get_for(form_id, identity(x_user_id))
    if row["submitted"]:
        return error(409, "form is already submitted")
    if body != {}:
        return error(400, "invalid form fields")
    absent = missing_names(row)
    if absent:
        events.info("incomplete onboarding form %s", form_id)
        return JSONResponse(
            status_code=422, content={"error": "incomplete", "missing_fields": absent}
        )
    row["submitted"] = True
    events.info("submitted onboarding form %s", form_id)
    return {"form_id": form_id, "state": "submitted"}
