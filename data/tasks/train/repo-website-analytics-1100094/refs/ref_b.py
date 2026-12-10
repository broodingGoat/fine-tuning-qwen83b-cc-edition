import logging
from secrets import token_hex

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
app.state.sites = {}
app.state.next_id = 1
events = logging.getLogger("app")

FIELDS = (
    "id", "domain", "contact_name", "contact_email",
    "ownership_note", "verification_token", "status",
)


class Registration(BaseModel):
    domain: str
    contact_name: str
    contact_email: str
    ownership_note: str


class Edit(BaseModel):
    contact_name: str | None = None
    contact_email: str | None = None
    ownership_note: str | None = None


class Verification(BaseModel):
    verification_token: str


@app.exception_handler(RequestValidationError)
async def validation_failure(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def identity(header):
    if header is None or header == "":
        raise HTTPException(401, "Authentication required")
    return header


def display(site):
    return {field: site[field] for field in FIELDS}


def find_for(site_id, header):
    user = identity(header)
    site = app.state.sites.get(site_id)
    if not site or site["owner_id"] != user:
        raise HTTPException(404, "Site not found")
    return site


@app.post("/sites")
def register(payload: Registration, x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    number = app.state.next_id
    app.state.next_id = number + 1
    site = payload.model_dump()
    site.update(
        id=number,
        owner_id=user,
        verification_token=token_hex(16),
        status="pending",
    )
    app.state.sites[number] = site
    events.info("created site %d", number)
    return display(site)


@app.get("/sites")
def index(x_user_id: str | None = Header(None)):
    user = identity(x_user_id)
    matches = filter(lambda site: site["owner_id"] == user, app.state.sites.values())
    return {"sites": list(map(display, matches))}


@app.get("/sites/{site_id}")
def show(site_id: int, x_user_id: str | None = Header(None)):
    return display(find_for(site_id, x_user_id))


@app.patch("/sites/{site_id}")
def edit(site_id: int, payload: Edit, x_user_id: str | None = Header(None)):
    site = find_for(site_id, x_user_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        site[field] = value
    events.info("edited site %d", site_id)
    return display(site)


@app.post("/sites/{site_id}/verify")
def verify(site_id: int, payload: Verification, x_user_id: str | None = Header(None)):
    site = find_for(site_id, x_user_id)
    if site["verification_token"] != payload.verification_token:
        raise HTTPException(400, "Verification failed")
    site["status"] = "verified"
    events.info("verified site %d", site_id)
    return display(site)
