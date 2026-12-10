from fastapi import FastAPI, Header, HTTPException, Depends, Path, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict
from uuid import uuid4
import logging
import traceback

# Configure app logger for activity (do not log personal data)
logger = logging.getLogger("app")
logger.setLevel(logging.INFO)
# If no handlers are configured by the environment, add a simple StreamHandler
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(ch)

app = FastAPI()

# In-memory storage:
# LEADS: id -> dict with keys:
#   id, owner_id, organiser_name, organiser_email, organiser_phone, billing_address, group_size, notes
LEADS: Dict[str, Dict[str, str]] = {}

ALLOWED_GROUP_SIZES = {"10-19", "20-49", "50+"}


# --- Models ---

class LeadCreate(BaseModel):
    organiser_name: str
    organiser_email: str
    organiser_phone: str
    billing_address: str
    group_size: str
    notes: str

    @validator("group_size")
    def validate_group_size(cls, v):
        if v not in ALLOWED_GROUP_SIZES:
            raise ValueError("invalid group_size")
        return v


class LeadUpdate(BaseModel):
    organiser_name: Optional[str] = None
    organiser_email: Optional[str] = None
    organiser_phone: Optional[str] = None
    billing_address: Optional[str] = None
    group_size: Optional[str] = None
    notes: Optional[str] = None

    @validator("group_size")
    def validate_group_size(cls, v):
        if v is not None and v not in ALLOWED_GROUP_SIZES:
            raise ValueError("invalid group_size")
        return v


class LeadListItem(BaseModel):
    id: str
    organiser_name: str
    group_size: str


class LeadDetail(BaseModel):
    id: str
    organiser_name: str
    group_size: str
    notes: str


# --- Dependencies and helpers ---


def get_user_id(x_user_id: Optional[str] = Header(None)):
    """
    Require the X-User-Id header on every request.
    Do not include personal data in error messages.
    """
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


def get_lead_or_404(lead_id: str, user_id: str) -> Dict[str, str]:
    """
    Retrieve a lead by id and ensure it belongs to the caller.
    If not found or not owned by user, raise 404 without revealing anything.
    """
    lead = LEADS.get(lead_id)
    if lead is None or lead.get("owner_id") != user_id:
        # Generic 404 to avoid revealing existence or ownership
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return lead


# --- Exception handlers for safe errors ---


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    # Log the full exception server-side without including request body/personal data
    # Keep the client-facing message generic
    logger.exception("internal error during request")
    return JSONResponse({"error": "internal error"}, status_code=500)


# --- Endpoints ---


@app.post("/group-leads", status_code=status.HTTP_201_CREATED, response_model=LeadListItem)
def create_group_lead(payload: LeadCreate, user_id: str = Depends(get_user_id)):
    """
    Create a new group lead for the caller.
    Returns only id, organiser_name and group_size.
    """
    # Create id and store full record in memory
    lead_id = str(uuid4())
    LEADS[lead_id] = {
        "id": lead_id,
        "owner_id": user_id,
        "organiser_name": payload.organiser_name,
        "organiser_email": payload.organiser_email,
        "organiser_phone": payload.organiser_phone,
        "billing_address": payload.billing_address,
        "group_size": payload.group_size,
        "notes": payload.notes,
    }

    # Log creation event without personal data. Log id and owner.
    logger.info("group_lead created id=%s owner=%s", lead_id, user_id)

    return LeadListItem(id=lead_id, organiser_name=payload.organiser_name, group_size=payload.group_size)


@app.get("/group-leads", response_model=List[LeadListItem])
def list_group_leads(user_id: str = Depends(get_user_id)):
    """
    Return the caller's group leads as a list of {id, organiser_name, group_size}.
    """
    results = []
    for lead in LEADS.values():
        if lead.get("owner_id") == user_id:
            results.append(LeadListItem(id=lead["id"], organiser_name=lead["organiser_name"], group_size=lead["group_size"]))
    return results


@app.get("/group-leads/search", response_model=List[LeadListItem])
def search_group_leads(q: Optional[str] = Query(None), user_id: str = Depends(get_user_id)):
    """
    Search the caller's group leads whose organiser_name contains q (case-insensitive).
    q is required for this endpoint.
    """
    if q is None or q.strip() == "":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="query required")
    q_lower = q.lower()
    results = []
    for lead in LEADS.values():
        if lead.get("owner_id") != user_id:
            continue
        if q_lower in (lead.get("organiser_name") or "").lower():
            results.append(LeadListItem(id=lead["id"], organiser_name=lead["organiser_name"], group_size=lead["group_size"]))
    return results


@app.get("/group-leads/{lead_id}", response_model=LeadDetail)
def get_group_lead(lead_id: str = Path(...), user_id: str = Depends(get_user_id)):
    """
    Return {id, organiser_name, group_size, notes} for a single lead owned by the caller.
    """
    lead = get_lead_or_404(lead_id, user_id)
    return LeadDetail(id=lead["id"], organiser_name=lead["organiser_name"], group_size=lead["group_size"], notes=lead["notes"])


@app.patch("/group-leads/{lead_id}", response_model=LeadDetail)
def update_group_lead(payload: LeadUpdate, lead_id: str = Path(...), user_id: str = Depends(get_user_id)):
    """
    Update any of the fields for a lead owned by the caller.
    Returns {id, organiser_name, group_size, notes}.
    """
    lead = get_lead_or_404(lead_id, user_id)

    # Apply updates; only update provided fields
    updatable_fields = ("organiser_name", "organiser_email", "organiser_phone", "billing_address", "group_size", "notes")
    for field in updatable_fields:
        val = getattr(payload, field)
        if val is not None:
            lead[field] = val

    # Return only allowed fields
    return LeadDetail(id=lead["id"], organiser_name=lead["organiser_name"], group_size=lead["group_size"], notes=lead["notes"])


@app.delete("/group-leads/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group_lead(lead_id: str = Path(...), user_id: str = Depends(get_user_id)):
    """
    Delete a group lead owned by the caller. Deletion removes the data.
    """
    lead = get_lead_or_404(lead_id, user_id)

    # Remove the record entirely
    try:
        del LEADS[lead_id]
    except KeyError:
        # If concurrently deleted or missing, behave as not found (do not leak)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")

    # Log deletion event without personal data
    logger.info("group_lead deleted id=%s owner=%s", lead_id, user_id)

    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
