from fastapi import FastAPI, Header, HTTPException, Request, status, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict
import uuid
import secrets
import string
import logging

app = FastAPI()
logger = logging.getLogger("app")

# In-memory storage for guest passes
# Structure:
# GUEST_PASSES: Dict[str, dict] where dict contains:
#   id, owner_id, visit_day, facility, member_name, member_email, member_phone, guest_name, pass_code
GUEST_PASSES: Dict[str, Dict] = {}


# Allowed values
VISIT_DAYS = {"weekday", "weekend"}
FACILITIES = {"pool", "gym", "sauna"}


# Pydantic models
class CreateGuestPassRequest(BaseModel):
    visit_day: str
    facility: str
    member_name: str
    member_email: str
    member_phone: str
    guest_name: str

    @validator("visit_day")
    def check_visit_day(cls, v):
        if v not in VISIT_DAYS:
            raise ValueError("invalid visit_day")
        return v

    @validator("facility")
    def check_facility(cls, v):
        if v not in FACILITIES:
            raise ValueError("invalid facility")
        return v


class LookupRequest(BaseModel):
    member_email: str
    pass_code: str


# Response helpers (return only the fields each endpoint needs)
def public_summary(record: Dict) -> Dict:
    return {"id": record["id"], "visit_day": record["visit_day"], "facility": record["facility"]}


def public_detail_for_owner(record: Dict) -> Dict:
    # As requested: {id, visit_day, facility, member_name, guest_name, member_email}
    return {
        "id": record["id"],
        "visit_day": record["visit_day"],
        "facility": record["facility"],
        "member_name": record["member_name"],
        "guest_name": record["guest_name"],
        "member_email": record["member_email"],
    }


# Dependency to get X-User-Id header for routes that require authentication
def get_x_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Generic error to avoid revealing details
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing user id")
    return x_user_id


def generate_pass_code(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


# Exception handlers to avoid leaking internals in errors
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log the exception for internal ops (no personal data)
    logger.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)


# POST /guest-passes
@app.post("/guest-passes", status_code=status.HTTP_201_CREATED)
def create_guest_pass(payload: CreateGuestPassRequest, x_user_id: str = Depends(get_x_user_id)):
    # Create record
    try:
        gid = uuid.uuid4().hex
        pass_code = generate_pass_code(8)
        record = {
            "id": gid,
            "owner_id": x_user_id,
            "visit_day": payload.visit_day,
            "facility": payload.facility,
            "member_name": payload.member_name,
            "member_email": payload.member_email,
            "member_phone": payload.member_phone,
            "guest_name": payload.guest_name,
            "pass_code": pass_code,
        }
        GUEST_PASSES[gid] = record
        # Log event without personal data
        logger.info("guest_pass_created id=%s owner=%s", gid, x_user_id)
        return {"id": gid, "visit_day": payload.visit_day, "facility": payload.facility, "pass_code": pass_code}
    except ValueError:
        # Validation handled by pydantic normally; include generic bad request
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid input")
    except Exception:
        # Let the generic exception handler deal with it
        raise


# GET /guest-passes/{id}
@app.get("/guest-passes/{pid}")
def get_guest_pass(pid: str, x_user_id: str = Depends(get_x_user_id)):
    record = GUEST_PASSES.get(pid)
    if record is None or record.get("owner_id") != x_user_id:
        # Do not reveal whether it exists or owned by someone else
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return public_detail_for_owner(record)


# GET /guest-passes (list for caller)
@app.get("/guest-passes")
def list_guest_passes(x_user_id: str = Depends(get_x_user_id)):
    results = [public_summary(r) for r in GUEST_PASSES.values() if r.get("owner_id") == x_user_id]
    return results


# DELETE /guest-passes/{id}
@app.delete("/guest-passes/{pid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_guest_pass(pid: str, x_user_id: str = Depends(get_x_user_id)):
    record = GUEST_PASSES.get(pid)
    if record is None or record.get("owner_id") != x_user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    # Remove data permanently
    try:
        del GUEST_PASSES[pid]
        logger.info("guest_pass_cancelled id=%s owner=%s", pid, x_user_id)
    except KeyError:
        # If concurrently deleted, just return 404
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)


# POST /guest-passes/lookup (no X-User-Id required)
@app.post("/guest-passes/lookup")
def lookup_guest_pass(payload: LookupRequest):
    # Find matching record by member_email and pass_code
    match = None
    for r in GUEST_PASSES.values():
        if r.get("member_email") == payload.member_email and r.get("pass_code") == payload.pass_code:
            match = r
            break
    if match is None:
        # Log lookup attempt generically without personal data
        logger.info("guest_pass_lookup no_match")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    # Log successful lookup without personal data
    logger.info("guest_pass_lookup id=%s", match["id"])
    return public_summary(match)
