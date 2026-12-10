from fastapi import FastAPI, Header, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, List
import uuid
import secrets
import string
import logging
import time
import traceback

# Logger for support team activity (must not contain personal data)
log = logging.getLogger("app")
if not log.handlers:
    # Basic configuration if the environment hasn't configured logging
    handler = logging.StreamHandler()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    handler.setFormatter(formatter)
    log.addHandler(handler)
log.setLevel(logging.INFO)

app = FastAPI()

# In-memory storage of transfers
# id -> transfer dict
TRANSFERS: Dict[str, Dict[str, Any]] = {}

ALLOWED_TICKET_TYPES = {"day", "weekend", "vip"}

# Pydantic schemas


class CreateTransferRequest(BaseModel):
    ticket_type: str
    festival_day: str
    holder_name: str
    holder_email: str
    holder_phone: str
    friend_email: str

    @validator("ticket_type")
    def ticket_type_allowed(cls, v):
        if v not in ALLOWED_TICKET_TYPES:
            raise ValueError("invalid ticket_type")
        return v


class LookupRequest(BaseModel):
    holder_email: str
    claim_code: str


# Dependency to require X-User-Id on most routes
def get_x_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="authentication required")
    return x_user_id


def generate_claim_code(length: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def public_fields_for_list(row: Dict[str, Any]) -> Dict[str, Any]:
    # Return only the fields needed for the list view
    return {"id": row["id"], "ticket_type": row["ticket_type"], "festival_day": row["festival_day"]}


def public_fields_for_detail(row: Dict[str, Any]) -> Dict[str, Any]:
    # Return only the fields needed for the detailed view
    return {
        "id": row["id"],
        "ticket_type": row["ticket_type"],
        "festival_day": row["festival_day"],
        "holder_name": row["holder_name"],
        "holder_email": row["holder_email"],
        "friend_email": row["friend_email"],
    }


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Do not expose internal details or personal data to the client
    log.exception("internal error processing request")
    return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/transfers", status_code=201)
def create_transfer(req: CreateTransferRequest, x_user_id: str = Depends(get_x_user_id)):
    """
    Create a ticket transfer belonging to the caller (X-User-Id).
    Returns id, ticket_type, festival_day, claim_code.
    """
    try:
        tid = str(uuid.uuid4())
        claim_code = generate_claim_code(8)
        transfer = {
            "id": tid,
            "owner_id": x_user_id,
            "ticket_type": req.ticket_type,
            "festival_day": req.festival_day,
            "holder_name": req.holder_name,
            "holder_email": req.holder_email,
            "holder_phone": req.holder_phone,
            "friend_email": req.friend_email,
            "claim_code": claim_code,
            "created_at": int(time.time()),
        }
        TRANSFERS[tid] = transfer

        # Log creation without personal data
        log.info("transfer created id=%s owner=%s", tid, x_user_id)

        return {"id": tid, "ticket_type": req.ticket_type, "festival_day": req.festival_day, "claim_code": claim_code}
    except ValueError:
        # Pydantic validators typically already handle invalid ticket_type -> 422,
        # but in case of manual ValueError, return 400.
        raise HTTPException(status_code=400, detail="invalid input")


@app.get("/transfers/{transfer_id}")
def get_transfer(transfer_id: str, x_user_id: str = Depends(get_x_user_id)):
    """
    Return detailed info about a transfer owned by the caller.
    """
    t = TRANSFERS.get(transfer_id)
    # Do not reveal whether the id exists if it's not owned by the caller
    if t is None or t.get("owner_id") != x_user_id:
        raise HTTPException(status_code=404, detail="not found")
    return public_fields_for_detail(t)


@app.get("/transfers")
def list_transfers(x_user_id: str = Depends(get_x_user_id)):
    """
    List transfers owned by the caller. Returns minimal fields.
    """
    results: List[Dict[str, Any]] = []
    for t in TRANSFERS.values():
        if t.get("owner_id") == x_user_id:
            results.append(public_fields_for_list(t))
    return results


@app.delete("/transfers/{transfer_id}", status_code=204)
def delete_transfer(transfer_id: str, x_user_id: str = Depends(get_x_user_id)):
    """
    Cancel (delete) a transfer. Deletes personal data.
    """
    t = TRANSFERS.get(transfer_id)
    if t is None or t.get("owner_id") != x_user_id:
        # Do not reveal existence
        raise HTTPException(status_code=404, detail="not found")

    # Remove the transfer entirely to delete personal data
    del TRANSFERS[transfer_id]

    # Log cancellation without personal data
    log.info("transfer canceled id=%s owner=%s", transfer_id, x_user_id)

    return JSONResponse(status_code=204, content=None)


@app.post("/transfers/lookup")
def lookup_transfer(req: LookupRequest):
    """
    Friend can look up a transfer by holder_email + claim_code.
    Returns id, ticket_type, festival_day for the matching transfer.
    Does not require X-User-Id.
    """
    # Linear search is fine for in-memory example
    for t in TRANSFERS.values():
        # Compare directly; holder_email is personal but we must use it for lookup.
        # Do not log the email or claim_code.
        if t.get("holder_email") == req.holder_email and t.get("claim_code") == req.claim_code:
            # Log the lookup (success) without personal data
            log.info("transfer lookup success id=%s", t["id"])
            return {"id": t["id"], "ticket_type": t["ticket_type"], "festival_day": t["festival_day"]}

    # Log the lookup miss (do not log searched values)
    log.info("transfer lookup miss")
    raise HTTPException(status_code=404, detail="not found")
