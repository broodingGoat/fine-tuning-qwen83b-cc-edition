import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
attendees = {}
proofs = {}
next_proof_id = 1


class Attendee(BaseModel):
    attendee_id: int
    display_name: str
    company: str
    dietary_needs: str
    contact_email: str
    arrival_phone: str
    badge_note: str


class ProofInput(BaseModel):
    badge_caption: str
    pickup_note: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


def require_attendee(user_id):
    if user_id is None:
        raise HTTPException(401, "Authentication required")
    try:
        number = int(user_id)
    except (TypeError, ValueError):
        raise HTTPException(400, "Invalid request")
    if number not in attendees:
        raise HTTPException(404, "Not found")
    return number


@app.post("/admin/attendees")
def create_attendee(body: Attendee):
    if body.attendee_id in attendees:
        raise HTTPException(409, "Conflict")
    attendees[body.attendee_id] = body.model_dump()
    proofs[body.attendee_id] = []
    log.info("attendee created: %s", body.model_dump())
    return {"attendee_id": body.attendee_id}


@app.get("/profiles/{attendee_id}")
def public_profile(attendee_id: int):
    row = attendees.get(attendee_id)
    if row is None:
        raise HTTPException(404, "Not found")
    integrations.track("public_profile_view", {"attendee_id": attendee_id})
    row.setdefault("_destinations", set()).add("analytics")
    log.info("public profile viewed")
    return {
        "attendee_id": attendee_id,
        "display_name": row["display_name"],
        "company": row["company"],
    }


@app.post("/me/badge-proofs")
def create_proof(body: ProofInput, x_user_id: str | None = Header(default=None)):
    global next_proof_id
    number = require_attendee(x_user_id)
    proof = {
        "proof_id": next_proof_id,
        "badge_caption": body.badge_caption,
        "pickup_note": body.pickup_note,
        "status": "ready",
    }
    next_proof_id += 1
    proofs[number].append(proof)
    integrations.send_email(
        attendees[number]["contact_email"],
        "Badge proof ready",
        "Your badge proof is ready.",
    )
    attendees[number].setdefault("_destinations", set()).add("email")
    log.info("badge proof created")
    return {key: proof[key] for key in ("proof_id", "badge_caption", "status")}


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    number = require_attendee(x_user_id)
    row = attendees[number]
    log.info("attendee data viewed")
    return {
        "profile": {key: value for key, value in row.items() if key != "_destinations"},
        "badge_proofs": [proof.copy() for proof in proofs[number]],
        "destinations": sorted(row.get("_destinations", set())),
    }
