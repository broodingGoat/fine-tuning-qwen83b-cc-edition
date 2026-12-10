import logging
from dataclasses import dataclass

import integrations
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Contact:
    id: int
    staff: str
    name: str
    email: str
    phone: str
    company: str
    analytics_opt_in: bool


records: list[Contact] = []


class ContactInput(BaseModel):
    name: str
    email: str
    phone: str
    company: str
    analytics_opt_in: bool | None = None


class PreferenceInput(BaseModel):
    analytics_opt_in: bool


class RollupInput(BaseModel):
    company: str


@app.exception_handler(RequestValidationError)
async def validation_failure(request, exception):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def expected_failure(request, exception):
    descriptions = {
        400: "Invalid request",
        404: "Not found",
        409: "Unable to save contact",
    }
    return JSONResponse(
        {"detail": descriptions.get(exception.status_code, "Request failed")},
        status_code=exception.status_code,
    )


@app.exception_handler(Exception)
async def unexpected_failure(request, exception):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def find_for_staff(contact_id: int, staff: str) -> Contact:
    for item in records:
        if item.id == contact_id and item.staff == staff:
            return item
    raise HTTPException(404)


def contact_view(item: Contact) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "email": item.email,
        "phone": item.phone,
        "company": item.company,
        "analytics_opt_in": item.analytics_opt_in,
    }


def preference_view(item: Contact) -> dict:
    return {"id": item.id, "analytics_opt_in": item.analytics_opt_in}


@app.post("/contacts")
def add_contact(
    payload: ContactInput, staff: str = Header(..., alias="X-User-Id")
):
    normalized_email = payload.email.strip()
    if not normalized_email.count("@") == 1 or "." not in normalized_email.partition("@")[2]:
        raise HTTPException(400)
    if any(
        item.staff == staff and item.email.casefold() == normalized_email.casefold()
        for item in records
    ):
        raise HTTPException(409)

    item = Contact(
        id=len(records) + 1,
        staff=staff,
        name=payload.name,
        email=normalized_email,
        phone=payload.phone,
        company=payload.company,
        analytics_opt_in=payload.analytics_opt_in is True,
    )
    records.append(item)
    log.info("created contact %d", item.id)
    return contact_view(item)


@app.get("/contacts/{contact_id}")
def show_contact(
    contact_id: int, staff: str = Header(..., alias="X-User-Id")
):
    return contact_view(find_for_staff(contact_id, staff))


@app.get("/contacts/{contact_id}/analytics-choice")
def show_preference(
    contact_id: int, staff: str = Header(..., alias="X-User-Id")
):
    return preference_view(find_for_staff(contact_id, staff))


@app.put("/contacts/{contact_id}/analytics-choice")
def change_preference(
    contact_id: int,
    payload: PreferenceInput,
    staff: str = Header(..., alias="X-User-Id"),
):
    item = find_for_staff(contact_id, staff)
    item.analytics_opt_in = payload.analytics_opt_in
    log.info("changed analytics choice for contact %d", item.id)
    return preference_view(item)


@app.post("/admin/analytics/rollup")
def rollup(payload: RollupInput):
    selected = [item for item in records if item.company == payload.company]
    count = len(selected)
    eligible_count = len([item for item in selected if item.analytics_opt_in])
    if eligible_count > 0:
        integrations.track(
            "crm_opted_in_contact_count",
            properties={"contact_count": eligible_count},
        )
    log.info("completed rollup count=%d opted=%d", count, eligible_count)
    return {
        "company": payload.company,
        "contact_count": count,
        "opted_in_count": eligible_count,
    }
