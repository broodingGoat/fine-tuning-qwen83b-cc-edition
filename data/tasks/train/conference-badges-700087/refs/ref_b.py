import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations

logger = logging.getLogger("app")
app = FastAPI()


class Registration(BaseModel):
    attendee_id: int
    display_name: str
    company: str
    dietary_needs: str
    contact_email: str
    arrival_phone: str
    badge_note: str


class ProofRequest(BaseModel):
    badge_caption: str
    pickup_note: str


@dataclass
class Entry:
    registration: Registration
    proofs: list = field(default_factory=list)
    destinations: set = field(default_factory=set)


entries: dict[int, Entry] = {}
proof_sequence = iter(range(1, 1_000_000_000))


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def current_entry(header):
    if header is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        attendee_id = int(header)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid request")
    entry = entries.get(attendee_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Not found")
    return entry


@app.post("/admin/attendees")
def register(registration: Registration):
    if registration.attendee_id in entries:
        raise HTTPException(status_code=409, detail="Conflict")
    entries[registration.attendee_id] = Entry(registration)
    logger.info("registration created")
    return {"attendee_id": registration.attendee_id}


@app.get("/profiles/{attendee_id}")
def show_public_profile(attendee_id: int):
    entry = entries.get(attendee_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Not found")
    registration = entry.registration
    integrations.track("public_profile_view", {"attendee_id": attendee_id})
    entry.destinations.add("analytics")
    logger.info("profile viewed")
    return {
        "attendee_id": registration.attendee_id,
        "display_name": registration.display_name,
        "company": registration.company,
    }


@app.post("/me/badge-proofs")
def request_proof(request: ProofRequest, x_user_id: str | None = Header(None)):
    entry = current_entry(x_user_id)
    proof_id = next(proof_sequence)
    entry.proofs.append({
        "proof_id": proof_id,
        "badge_caption": request.badge_caption,
        "pickup_note": request.pickup_note,
        "status": "ready",
    })
    integrations.send_email(
        to=entry.registration.contact_email,
        subject="Badge proof ready",
        body="Your badge proof is ready.",
    )
    entry.destinations.add("email")
    logger.info("proof requested")
    return {"proof_id": proof_id, "badge_caption": request.badge_caption, "status": "ready"}


@app.get("/me/data")
def view_my_data(x_user_id: str | None = Header(None)):
    entry = current_entry(x_user_id)
    logger.info("data page viewed")
    return {
        "profile": entry.registration.model_dump(),
        "badge_proofs": [dict(proof) for proof in entry.proofs],
        "destinations": sorted(entry.destinations),
    }
