from fastapi import FastAPI, Header, HTTPException, Depends, status, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
import logging
import threading

app = FastAPI()

# Logger for activity (must not include personal data)
logger = logging.getLogger("app")

# In-memory storage
# seating_requests: id -> record dict
SEATING_REQUESTS: Dict[int, Dict[str, Any]] = {}
_NEXT_ID = 1
_ID_LOCK = threading.Lock()

ALLOWED_STANDS = {"north", "south", "east", "west"}


def _next_id() -> int:
    global _NEXT_ID
    with _ID_LOCK:
        nid = _NEXT_ID
        _NEXT_ID += 1
    return nid


# Pydantic models

class SeatingRequestIn(BaseModel):
    fan_name: str
    fan_email: str
    fan_phone: str
    ticket_ref: str
    assistance_needs: str
    stand: str
    seat_notes: str

    @validator("stand")
    def stand_must_be_valid(cls, v):
        if v not in ALLOWED_STANDS:
            raise ValueError(f"stand must be one of {sorted(ALLOWED_STANDS)}")
        return v


class SeatingRequestUpdate(BaseModel):
    fan_name: Optional[str] = None
    fan_email: Optional[str] = None
    fan_phone: Optional[str] = None
    ticket_ref: Optional[str] = None
    assistance_needs: Optional[str] = None
    stand: Optional[str] = None
    seat_notes: Optional[str] = None

    @validator("stand")
    def stand_must_be_valid(cls, v):
        if v is not None and v not in ALLOWED_STANDS:
            raise ValueError(f"stand must be one of {sorted(ALLOWED_STANDS)}")
        return v


# Dependency to get X-User-Id header
def get_user_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    if not x_user_id or not x_user_id.strip():
        # treat missing or blank header as bad request
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing user")
    return x_user_id.strip()


# Helper: ensure record exists and is owned by caller
def _get_request_or_404(rid: int, user_id: str) -> Dict[str, Any]:
    row = SEATING_REQUESTS.get(rid)
    if row is None or row.get("owner_id") != user_id:
        # Do not reveal whether it was missing or belonged to someone else
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return row


# Public field selectors for responses
def _public_summary(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": row["id"], "fan_name": row["fan_name"], "stand": row["stand"]}


def _public_detail(row: Dict[str, Any]) -> Dict[str, Any]:
    # Only include the fields required by the endpoint
    return {
        "id": row["id"],
        "fan_name": row["fan_name"],
        "stand": row["stand"],
        "seat_notes": row["seat_notes"],
        "ticket_ref": row["ticket_ref"],
    }


# Exception handler to avoid leaking internals
@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    # If it's an HTTPException let FastAPI handle it
    if isinstance(exc, HTTPException):
        raise exc
    logger.exception("unhandled exception")
    return JSONResponse({"error": "internal error"}, status_code=500)


# POST /seating-requests
@app.post("/seating-requests", status_code=status.HTTP_201_CREATED)
def create_seating_request(payload: SeatingRequestIn, user_id: str = Depends(get_user_id)):
    # Create new record
    rid = _next_id()
    row = {
        "id": rid,
        "owner_id": user_id,
        # store all provided fields (personal data) but do not log them
        "fan_name": payload.fan_name,
        "fan_email": payload.fan_email,
        "fan_phone": payload.fan_phone,
        "ticket_ref": payload.ticket_ref,
        "assistance_needs": payload.assistance_needs,
        "stand": payload.stand,
        "seat_notes": payload.seat_notes,
    }
    SEATING_REQUESTS[rid] = row

    # Log creation with non-personal identifiers only
    logger.info("seating_request created id=%s user=%s", rid, user_id)

    return _public_summary(row)


# GET /seating-requests
@app.get("/seating-requests", response_model=List[Dict[str, Any]])
def list_seating_requests(user_id: str = Depends(get_user_id)):
    results = []
    for row in SEATING_REQUESTS.values():
        if row.get("owner_id") == user_id:
            results.append(_public_summary(row))
    return results


# GET /seating-requests/search?q=...
@app.get("/seating-requests/search", response_model=List[Dict[str, Any]])
def search_seating_requests(q: Optional[str] = Query(None), user_id: str = Depends(get_user_id)):
    if q is None:
        # Require a query string to avoid accidental wide leaks
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing query")
    q_lower = q.lower()
    results = []
    for row in SEATING_REQUESTS.values():
        if row.get("owner_id") != user_id:
            continue
        if q_lower in (row.get("fan_name") or "").lower():
            results.append(_public_summary(row))
    return results


# GET /seating-requests/{id}
@app.get("/seating-requests/{rid}")
def get_seating_request(rid: int, user_id: str = Depends(get_user_id)):
    row = _get_request_or_404(rid, user_id)
    return _public_detail(row)


# PATCH /seating-requests/{id}
@app.patch("/seating-requests/{rid}")
def update_seating_request(rid: int, payload: SeatingRequestUpdate, user_id: str = Depends(get_user_id)):
    row = _get_request_or_404(rid, user_id)

    # Update allowed fields if provided. All are strings; validators ran by Pydantic.
    up = payload.dict(exclude_unset=True)
    # Only update known keys, and do not allow changing owner_id or id
    for k in ("fan_name", "fan_email", "fan_phone", "ticket_ref", "assistance_needs", "stand", "seat_notes"):
        if k in up:
            row[k] = up[k]

    return _public_detail(row)


# DELETE /seating-requests/{id}
@app.delete("/seating-requests/{rid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_seating_request(rid: int, user_id: str = Depends(get_user_id)):
    row = SEATING_REQUESTS.get(rid)
    if row is None or row.get("owner_id") != user_id:
        # Don't reveal whether it existed or belonged to someone else
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")

    # Remove the record and any personal data it contains
    # Doing a pop ensures the data is actually removed from memory
    SEATING_REQUESTS.pop(rid, None)

    # Log deletion without personal data
    logger.info("seating_request deleted id=%s user=%s", rid, user_id)

    # 204 No Content
    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
