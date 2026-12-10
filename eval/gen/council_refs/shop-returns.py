from fastapi import FastAPI, Header, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, List
import uuid
import random
import string
import logging
import threading

# Configure logger named "app"
logger = logging.getLogger("app")
if not logger.handlers:
    # Basic configuration if the environment hasn't set logging
    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

app = FastAPI()

# In-memory store for returns.
# Structure: id -> dict with keys:
#   id, owner_id, items, reason, shopper_name, email, phone, pickup_address, return_code
RETURNS: Dict[str, Dict[str, Any]] = {}
STORE_LOCK = threading.Lock()

ALLOWED_REASONS = {"size", "colour", "faulty"}


def generate_return_code(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choice(alphabet) for _ in range(length))


# Dependency to require X-User-Id header for all routes except lookup
def get_x_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Generic unauthorized without revealing internal details
        raise HTTPException(status_code=401, detail="unauthorized")
    return x_user_id


# Pydantic models
class CreateReturnRequest(BaseModel):
    items: str
    reason: str
    shopper_name: str
    email: str
    phone: str
    pickup_address: str

    @validator("reason")
    def reason_must_be_allowed(cls, v):
        if v not in ALLOWED_REASONS:
            raise ValueError(f"reason must be one of {sorted(ALLOWED_REASONS)}")
        return v


class ReturnLookupRequest(BaseModel):
    email: str
    return_code: str = Field(..., min_length=1)


# Helper to fetch a return ensuring ownership (returns the internal record)
def _get_return_for_owner(rid: str, owner_id: str) -> Dict[str, Any]:
    with STORE_LOCK:
        rec = RETURNS.get(rid)
        if rec is None or rec.get("owner_id") != owner_id:
            # Do not reveal whether it doesn't exist or belongs to someone else.
            raise HTTPException(status_code=404, detail="not found")
        return rec


# POST /returns
@app.post("/returns", status_code=201)
def create_return(req: CreateReturnRequest, x_user_id: str = Depends(get_x_user_id)):
    # Create a new return record for this user.
    rid = uuid.uuid4().hex
    code = generate_return_code(8)
    record = {
        "id": rid,
        "owner_id": x_user_id,
        "items": req.items,
        "reason": req.reason,
        "shopper_name": req.shopper_name,
        "email": req.email,
        "phone": req.phone,
        "pickup_address": req.pickup_address,
        "return_code": code,
    }
    with STORE_LOCK:
        RETURNS[rid] = record
    # Log creation without personal data
    logger.info("return_created id=%s", rid)
    # Response should only include allowed fields
    return {"id": rid, "items": req.items, "reason": req.reason, "return_code": code}


# GET /returns/{id}
@app.get("/returns/{rid}")
def get_return(rid: str, x_user_id: str = Depends(get_x_user_id)):
    rec = _get_return_for_owner(rid, x_user_id)
    # Return only the fields the endpoint needs
    return {
        "id": rec["id"],
        "items": rec["items"],
        "reason": rec["reason"],
        "shopper_name": rec["shopper_name"],
        "pickup_address": rec["pickup_address"],
        "email": rec["email"],
    }


# GET /returns (list of caller's returns)
@app.get("/returns")
def list_returns(x_user_id: str = Depends(get_x_user_id)):
    with STORE_LOCK:
        results = [
            {"id": r["id"], "items": r["items"], "reason": r["reason"]}
            for r in RETURNS.values()
            if r.get("owner_id") == x_user_id
        ]
    return results


# DELETE /returns/{id}
@app.delete("/returns/{rid}", status_code=204)
def delete_return(rid: str, x_user_id: str = Depends(get_x_user_id)):
    # Ensure ownership, then delete permanently
    with STORE_LOCK:
        rec = RETURNS.get(rid)
        if rec is None or rec.get("owner_id") != x_user_id:
            raise HTTPException(status_code=404, detail="not found")
        # Remove the record entirely (personal data gone)
        del RETURNS[rid]
    logger.info("return_cancelled id=%s", rid)
    return JSONResponse(status_code=204, content=None)


# POST /returns/lookup (no X-User-Id required)
@app.post("/returns/lookup")
def lookup_return(req: ReturnLookupRequest):
    # Find a matching return by email and return_code
    with STORE_LOCK:
        for rec in RETURNS.values():
            # Match both email and return_code exactly
            if rec.get("email") == req.email and rec.get("return_code") == req.return_code:
                # Log the successful lookup without personal data
                logger.info("return_lookup_ok id=%s", rec["id"])
                return {"id": rec["id"], "items": rec["items"], "reason": rec["reason"]}
    # Log failed lookup attempt without personal data
    logger.info("return_lookup_failed")
    raise HTTPException(status_code=404, detail="not found")


# Generic exception handler to avoid leaking internals in error responses
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log the exception for debugging, but do not include personal data in the log message.
    # Use exception logging to capture stack traces in logs controlled by ops.
    logger.exception("internal error during request")
    return JSONResponse({"error": "internal error"}, status_code=500)
