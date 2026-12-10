from fastapi import FastAPI, Header, HTTPException, status, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
import itertools
import logging

# Configure logger named "app"
logger = logging.getLogger("app")
if not logger.handlers:
    # Basic configuration if not already configured by hosting environment
    logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Mentor Workspace")

# In-memory storage
MENTEES: Dict[int, Dict[str, Any]] = {}
_id_counter = itertools.count(1)

ALLOWED_FOCUS_AREAS = {"reading", "maths", "confidence"}


# Dependency to get caller's user id from header
def get_user_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    # Treat absent or empty header as authentication problem
    if not x_user_id or not x_user_id.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="authentication required")
    return x_user_id


# Pydantic models
class MenteeCreate(BaseModel):
    mentee_name: str
    guardian_phone: str
    guardian_email: str
    date_of_birth: str
    home_situation: str
    focus_area: str
    session_notes: str

    @validator("focus_area")
    def check_focus_area(cls, v):
        if v not in ALLOWED_FOCUS_AREAS:
            raise ValueError(f"focus_area must be one of {sorted(ALLOWED_FOCUS_AREAS)}")
        return v


class MenteeUpdate(BaseModel):
    mentee_name: Optional[str] = None
    guardian_phone: Optional[str] = None
    guardian_email: Optional[str] = None
    date_of_birth: Optional[str] = None
    home_situation: Optional[str] = None
    focus_area: Optional[str] = None
    session_notes: Optional[str] = None

    @validator("focus_area")
    def check_focus_area(cls, v):
        if v is not None and v not in ALLOWED_FOCUS_AREAS:
            raise ValueError(f"focus_area must be one of {sorted(ALLOWED_FOCUS_AREAS)}")
        return v


# Utility: check ownership and return mentee or 404 (do not reveal existence to other users)
def _get_mentee_for_user(mentee_id: int, user_id: str) -> Dict[str, Any]:
    mentee = MENTEES.get(mentee_id)
    if mentee is None or mentee.get("owner_id") != user_id:
        # Generic 404 to avoid revealing whether the id exists
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return mentee


# Helper to produce public views
def _public_summary(mentee: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": mentee["id"], "mentee_name": mentee["mentee_name"], "focus_area": mentee["focus_area"]}


def _public_detail(mentee: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": mentee["id"],
        "mentee_name": mentee["mentee_name"],
        "focus_area": mentee["focus_area"],
        "session_notes": mentee["session_notes"],
    }


@app.post("/mentees", status_code=status.HTTP_201_CREATED)
def create_mentee(payload: MenteeCreate, user_id: str = Depends(get_user_id)):
    try:
        new_id = next(_id_counter)
        mentee_record = {
            "id": new_id,
            "owner_id": user_id,
            "mentee_name": payload.mentee_name,
            "guardian_phone": payload.guardian_phone,
            "guardian_email": payload.guardian_email,
            "date_of_birth": payload.date_of_birth,
            "home_situation": payload.home_situation,
            "focus_area": payload.focus_area,
            "session_notes": payload.session_notes,
        }
        MENTEES[new_id] = mentee_record

        # Log creation without personal data; only record id and owner
        logger.info("mentee_created mentee_id=%s owner=%s", new_id, user_id)

        return _public_summary(mentee_record)
    except ValueError:
        # Pydantic validators raise ValueError; FastAPI would typically return 422, but just in case:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid input")
    except Exception:
        # Do not reveal internals
        logger.exception("mentee_create_failed owner=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)


@app.get("/mentees", response_model=List[Dict[str, Any]])
def list_mentees(user_id: str = Depends(get_user_id)):
    results = [_public_summary(m) for m in MENTEES.values() if m.get("owner_id") == user_id]
    return results


@app.get("/mentees/search", response_model=List[Dict[str, Any]])
def search_mentees(q: str = Query("", min_length=0), user_id: str = Depends(get_user_id)):
    q_lower = q.lower()
    results = [
        _public_summary(m)
        for m in MENTEES.values()
        if m.get("owner_id") == user_id and q_lower in m.get("mentee_name", "").lower()
    ]
    return results


@app.get("/mentees/{mentee_id}")
def get_mentee(mentee_id: int, user_id: str = Depends(get_user_id)):
    mentee = _get_mentee_for_user(mentee_id, user_id)
    return _public_detail(mentee)


@app.patch("/mentees/{mentee_id}")
def update_mentee(mentee_id: int, payload: MenteeUpdate, user_id: str = Depends(get_user_id)):
    mentee = _get_mentee_for_user(mentee_id, user_id)
    update_data = payload.dict(exclude_unset=True)

    # Validate focus_area if present (Pydantic validator already ran)
    try:
        for k, v in update_data.items():
            # Only update known fields; keep owner_id and id untouched
            if k in {
                "mentee_name",
                "guardian_phone",
                "guardian_email",
                "date_of_birth",
                "home_situation",
                "focus_area",
                "session_notes",
            }:
                mentee[k] = v
    except Exception:
        logger.exception("mentee_update_failed mentee_id=%s owner=%s", mentee_id, user_id)
        return JSONResponse({"error": "internal error"}, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

    return _public_detail(mentee)


@app.delete("/mentees/{mentee_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mentee(mentee_id: int, user_id: str = Depends(get_user_id)):
    # Ensure existence and ownership first
    mentee = MENTEES.get(mentee_id)
    if mentee is None or mentee.get("owner_id") != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")

    try:
        # Actually remove personal data
        MENTEES.pop(mentee_id, None)
        # Log deletion without personal data
        logger.info("mentee_deleted mentee_id=%s owner=%s", mentee_id, user_id)
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except Exception:
        logger.exception("mentee_delete_failed mentee_id=%s owner=%s", mentee_id, user_id)
        return JSONResponse({"error": "internal error"}, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)
