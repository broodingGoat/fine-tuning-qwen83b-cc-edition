import logging

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
contacts = {}
next_id = 1


class NewContact(BaseModel):
    name: str
    email: str
    phone: str
    company: str
    analytics_opt_in: bool | None = None


class Choice(BaseModel):
    analytics_opt_in: bool


class CompanyRequest(BaseModel):
    company: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    messages = {
        400: "Invalid request",
        404: "Not found",
        409: exc.detail,
    }
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": messages.get(exc.status_code, "Request failed")},
    )


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def owned(contact_id, user_id):
    record = contacts.get(contact_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404)
    return record


def public(record):
    return {
        key: record[key]
        for key in ("id", "name", "email", "phone", "company", "analytics_opt_in")
    }


@app.post("/contacts")
def create_contact(
    data: NewContact, user_id: str = Header(..., alias="X-User-Id")
):
    global next_id
    email = data.email.strip()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400)
    for record in contacts.values():
        if record["owner"] == user_id and record["email"].lower() == email.lower():
            raise HTTPException(
                status_code=409, detail=f"Email already used: {record['email']}"
            )

    record = {
        "id": next_id,
        "owner": user_id,
        "name": data.name,
        "email": email,
        "phone": data.phone,
        "company": data.company,
        "analytics_opt_in": data.analytics_opt_in is True,
    }
    contacts[next_id] = record
    next_id += 1
    logger.info("contact_created id=%s", record["id"])
    return public(record)


@app.get("/contacts/{contact_id}")
def get_contact(contact_id: int, user_id: str = Header(..., alias="X-User-Id")):
    return public(owned(contact_id, user_id))


@app.get("/contacts/{contact_id}/analytics-choice")
def get_choice(contact_id: int, user_id: str = Header(..., alias="X-User-Id")):
    record = owned(contact_id, user_id)
    return {"id": record["id"], "analytics_opt_in": record["analytics_opt_in"]}


@app.put("/contacts/{contact_id}/analytics-choice")
def set_choice(
    contact_id: int,
    choice: Choice,
    user_id: str = Header(..., alias="X-User-Id"),
):
    record = owned(contact_id, user_id)
    record["analytics_opt_in"] = choice.analytics_opt_in
    logger.info("contact_choice_changed id=%s", contact_id)
    return {"id": contact_id, "analytics_opt_in": record["analytics_opt_in"]}


@app.post("/admin/analytics/rollup")
def company_rollup(query: CompanyRequest):
    matching = [r for r in contacts.values() if r["company"] == query.company]
    opted = sum(r["analytics_opt_in"] for r in matching)
    if opted:
        integrations.track(
            "crm_opted_in_contact_count", {"contact_count": opted}
        )
    logger.info("company_rollup count=%s opted=%s", len(matching), opted)
    return {
        "company": query.company,
        "contact_count": len(matching),
        "opted_in_count": opted,
    }
