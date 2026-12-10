from fastapi import FastAPI, HTTPException, Header, Depends, Response
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict
import uuid
import secrets
import string
import logging

app = FastAPI()
log = logging.getLogger("app")

# In-memory storage of will-call bookings
# id -> record
WILL_CALLS: Dict[str, Dict] = {}

# Allowed seat blocks
ALLOWED_SEAT_BLOCKS = {"stalls", "circle", "balcony"}


def make_collection_code(length: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


# Dependency to enforce X-User-Id header on routes that need it
def get_current_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Do not reveal details in error messages
        raise HTTPException(status_code=401, detail="authentication required")
    return x_user_id


# Request models
class CreateWillCallRequest(BaseModel):
    show_title: str
    seat_block: str
    buyer_name: str
    buyer_email: str
    buyer_phone: str
    card_last4: str

    @validator("seat_block")
    def seat_block_must_be_allowed(cls, v):
        if v not in ALLOWED_SEAT_BLOCKS:
            raise ValueError("invalid seat_block")
        return v

    @validator("card_last4")
    def card_last4_must_be_4_chars(cls, v):
        if not isinstance(v, str) or len(v) == 0:
            raise ValueError("invalid card_last4")
        # We won't validate digits strictly here; keep validation minimal.
        return v


class LookupRequest(BaseModel):
    buyer_email: str
    collection_code: str


# Response helper to limit fields
def public_listing_fields(record: Dict) -> Dict:
    return {
        "id": record["id"],
        "show_title": record["show_title"],
        "seat_block": record["seat_block"],
    }


def public_detail_fields(record: Dict) -> Dict:
    return {
        "id": record["id"],
        "show_title": record["show_title"],
        "seat_block": record["seat_block"],
        "buyer_name": record["buyer_name"],
        "buyer_email": record["buyer_email"],
    }


@app.post("/will-call", status_code=201)
def create_will_call(
    req: CreateWillCallRequest, user_id: str = Depends(get_current_user_id)
):
    """
    Create a will-call booking for the caller (user identified by X-User-Id header).
    Returns id, show_title, seat_block, collection_code.
    """
    try:
        # Create record
        rid = uuid.uuid4().hex
        code = make_collection_code(8)
        record = {
            "id": rid,
            "show_title": req.show_title,
            "seat_block": req.seat_block,
            "buyer_name": req.buyer_name,
            "buyer_email": req.buyer_email,
            "buyer_phone": req.buyer_phone,
            "card_last4": req.card_last4,
            "collection_code": code,
            "owner_id": user_id,
        }
        WILL_CALLS[rid] = record

        # Log creation without personal data
        log.info("will_call_created id=%s owner_id=%s", rid, user_id)

        return {"id": rid, "show_title": req.show_title, "seat_block": req.seat_block, "collection_code": code}
    except ValueError:
        # Pydantic validators raise ValueError which FastAPI normally turns into 422,
        # but just in case, return a 400 with generic message.
        raise HTTPException(status_code=400, detail="invalid input")
    except Exception:
        log.exception("will_call_create_failed")
        raise HTTPException(status_code=500, detail="internal error")


@app.get("/will-call/{rid}")
def get_will_call(rid: str, user_id: str = Depends(get_current_user_id)):
    """
    Return details for a will-call booking. Only the owner may retrieve it.
    Returns id, show_title, seat_block, buyer_name, buyer_email.
    """
    rec = WILL_CALLS.get(rid)
    if rec is None or rec.get("owner_id") != user_id:
        # Do not reveal whether the id exists or who owns it
        raise HTTPException(status_code=404, detail="not found")
    return public_detail_fields(rec)


@app.get("/will-call")
def list_will_calls(user_id: str = Depends(get_current_user_id)):
    """
    List will-call bookings belonging to the caller.
    Returns list of objects with id, show_title, seat_block.
    """
    results = [
        public_listing_fields(rec)
        for rec in WILL_CALLS.values()
        if rec.get("owner_id") == user_id
    ]
    return results


@app.delete("/will-call/{rid}", status_code=204)
def delete_will_call(rid: str, user_id: str = Depends(get_current_user_id)):
    """
    Cancel (delete) a will-call booking. Only the owner may delete it.
    This actually removes the data.
    """
    rec = WILL_CALLS.get(rid)
    if rec is None or rec.get("owner_id") != user_id:
        raise HTTPException(status_code=404, detail="not found")

    # Remove the record entirely to purge personal data
    try:
        del WILL_CALLS[rid]
        log.info("will_call_cancelled id=%s owner_id=%s", rid, user_id)
        return Response(status_code=204)
    except Exception:
        log.exception("will_call_cancel_failed id=%s owner_id=%s", rid, user_id)
        raise HTTPException(status_code=500, detail="internal error")


@app.post("/will-call/lookup")
def lookup_will_call(req: LookupRequest):
    """
    Lookup a will-call booking by buyer_email and collection_code.
    Intended for a friend to pick up tickets. No X-User-Id required.
    Returns id, show_title, seat_block if a matching booking exists.
    """
    try:
        # Find first matching booking
        for rec in WILL_CALLS.values():
            # Match both email and collection code exactly
            if rec.get("buyer_email") == req.buyer_email and rec.get("collection_code") == req.collection_code:
                # Log lookup without any personal details
                log.info("will_call_lookup id=%s found", rec["id"])
                return public_listing_fields(rec)
        # No match
        log.info("will_call_lookup no_match")
        raise HTTPException(status_code=404, detail="not found")
    except HTTPException:
        # Re-raise to let FastAPI handle it
        raise
    except Exception:
        log.exception("will_call_lookup_failed")
        raise HTTPException(status_code=500, detail="internal error")
