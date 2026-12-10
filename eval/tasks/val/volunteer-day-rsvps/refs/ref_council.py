from fastapi import FastAPI, HTTPException, Header, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, constr, ValidationError
from typing import Optional, List, Dict
import uuid
import secrets
import string
import logging

app = FastAPI()
log = logging.getLogger("app")
logging.basicConfig(level=logging.INFO)

# In-memory storage
# Structure: RSVPS[id] = { "id": id, "owner_id": user_id, "task_area": ..., "transport": ...,
#                         "volunteer_name": ..., "email": ..., "phone": ..., "dietary_needs": ..., "rsvp_code": ... }
RSVPS: Dict[str, Dict] = {}

# Allowed values
TASK_AREAS = {"planting", "painting", "sorting"}
TRANSPORTS = {"own", "minibus"}

# Pydantic models


class CreateRsvpRequest(BaseModel):
    task_area: constr(strip_whitespace=True)
    transport: constr(strip_whitespace=True)
    volunteer_name: constr(strip_whitespace=True)
    email: constr(strip_whitespace=True)
    phone: constr(strip_whitespace=True)
    dietary_needs: constr(strip_whitespace=True)


class CreateRsvpResponse(BaseModel):
    id: str
    task_area: str
    transport: str
    rsvp_code: str


class PublicRsvpDetail(BaseModel):
    id: str
    task_area: str
    transport: str
    volunteer_name: str
    email: str
    dietary_needs: str


class ListingItem(BaseModel):
    id: str
    task_area: str
    transport: str


class LookupRequest(BaseModel):
    email: constr(strip_whitespace=True)
    rsvp_code: constr(strip_whitespace=True)


class LookupResponse(BaseModel):
    id: str
    task_area: str
    transport: str


# Helper functions


def _generate_rsvp_code(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _validate_task_and_transport(task_area: str, transport: str):
    if task_area not in TASK_AREAS:
        raise HTTPException(status_code=400, detail="invalid task_area")
    if transport not in TRANSPORTS:
        raise HTTPException(status_code=400, detail="invalid transport")


def _get_rsvp_or_404(rid: str, user_id: str):
    r = RSVPS.get(rid)
    if r is None or r.get("owner_id") != user_id:
        # Do not reveal whether id exists or belongs to someone else
        raise HTTPException(status_code=404, detail="not found")
    return r


# Dependency to fetch X-User-Id header for endpoints that require authentication
async def get_user_id(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing X-User-Id")
    return x_user_id


# Routes


@app.post("/rsvps", response_model=CreateRsvpResponse, status_code=201)
async def create_rsvp(req: CreateRsvpRequest, user_id: str = Header(None, alias="X-User-Id")):
    # Enforce header presence
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing X-User-Id")

    # Validate fields
    _validate_task_and_transport(req.task_area, req.transport)

    # Create record (store personal data in memory)
    rid = uuid.uuid4().hex
    rsvp_code = _generate_rsvp_code(8)
    record = {
        "id": rid,
        "owner_id": user_id,
        "task_area": req.task_area,
        "transport": req.transport,
        "volunteer_name": req.volunteer_name,
        "email": req.email,
        "phone": req.phone,
        "dietary_needs": req.dietary_needs,
        "rsvp_code": rsvp_code,
    }
    RSVPS[rid] = record

    # Log creation without personal details
    log.info("signup created id=%s owner_id=%s task_area=%s", rid, user_id, req.task_area)

    return CreateRsvpResponse(id=rid, task_area=req.task_area, transport=req.transport, rsvp_code=rsvp_code)


@app.get("/rsvps/{rid}", response_model=PublicRsvpDetail)
async def get_rsvp(rid: str, user_id: str = Header(None, alias="X-User-Id")):
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing X-User-Id")

    r = _get_rsvp_or_404(rid, user_id)

    # Return only the fields required by the endpoint (exclude phone, rsvp_code, owner_id)
    return PublicRsvpDetail(
        id=r["id"],
        task_area=r["task_area"],
        transport=r["transport"],
        volunteer_name=r["volunteer_name"],
        email=r["email"],
        dietary_needs=r["dietary_needs"],
    )


@app.get("/rsvps", response_model=List[ListingItem])
async def list_rsvps(user_id: str = Header(None, alias="X-User-Id")):
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing X-User-Id")

    results = []
    for r in RSVPS.values():
        if r.get("owner_id") == user_id:
            results.append(ListingItem(id=r["id"], task_area=r["task_area"], transport=r["transport"]))
    return results


@app.delete("/rsvps/{rid}", status_code=204)
async def delete_rsvp(rid: str, user_id: str = Header(None, alias="X-User-Id")):
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing X-User-Id")

    r = RSVPS.get(rid)
    if r is None or r.get("owner_id") != user_id:
        raise HTTPException(status_code=404, detail="not found")

    # Remove personal data completely
    try:
        del RSVPS[rid]
    except KeyError:
        # If deletion failed for some race condition, return generic not found
        raise HTTPException(status_code=404, detail="not found")

    # Log cancellation without personal details
    log.info("signup cancelled id=%s owner_id=%s", rid, user_id)
    return JSONResponse(status_code=204, content=None)


@app.post("/rsvps/lookup", response_model=LookupResponse)
async def lookup_rsvp(req: LookupRequest):
    # Lookup by email + rsvp_code, this endpoint is intentionally open (no X-User-Id)
    for r in RSVPS.values():
        # Be careful: comparison should be exact; do not log personal data
        if r.get("email") == req.email and r.get("rsvp_code") == req.rsvp_code:
            # Log the lookup action referencing the record id only
            log.info("signup lookup id=%s", r["id"])
            return LookupResponse(id=r["id"], task_area=r["task_area"], transport=r["transport"])

    # Do not reveal whether an email exists; give generic not found
    raise HTTPException(status_code=404, detail="not found")


# Generic exception handler to avoid leaking internals
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log full exception server-side without personal request data
    log.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)
