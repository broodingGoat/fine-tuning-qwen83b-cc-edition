from fastapi import FastAPI, Header, HTTPException, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, constr, validator
from typing import Optional, List, Dict
from enum import Enum
from datetime import datetime, timezone
import logging
import threading

app = FastAPI()
logger = logging.getLogger("app")
logging.basicConfig(level=logging.INFO)

# In-memory stores
PROFILES: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict
REVIEWS: List[Dict] = []  # list of {id, user_id, screen_name, at}
TOTAL_REVIEWS = 0
# Locks for thread safety in this in-memory example
_store_lock = threading.Lock()
_id_lock = threading.Lock()
_next_review_id = 1

# Allowed specialities
class Speciality(str, Enum):
    audio = "audio"
    phones = "phones"
    laptops = "laptops"

# Pydantic models
class ProfileIn(BaseModel):
    screen_name: constr(min_length=1)
    email: constr(min_length=1)
    phone: constr(min_length=1)
    shipping_address: constr(min_length=1)
    legal_name: constr(min_length=1)
    speciality: Speciality

class ProfileOut(BaseModel):
    screen_name: str
    email: str
    phone: str
    shipping_address: str
    legal_name: str
    speciality: Speciality

class DirectoryEntry(BaseModel):
    user_id: str
    screen_name: str
    speciality: Speciality

class ReviewCreated(BaseModel):
    id: int
    at: str

class RecentReviewEntry(BaseModel):
    user_id: str
    screen_name: str
    at: str

# Dependency to fetch user id from header for endpoints that require it
def get_user_id(x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="missing user id")
    return x_user_id

# Generic exception handler to avoid leaking internals
@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    # Do not log personal data; log exception for diagnostics
    logger.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)

# PUT /reviewers/me - create or replace caller's profile
@app.put("/reviewers/me", response_model=ProfileOut)
def put_reviewer_me(profile: ProfileIn, user_id: str = Depends(get_user_id)):
    # Create or replace profile for the caller
    with _store_lock:
        PROFILES[user_id] = {
            "screen_name": profile.screen_name,
            "email": profile.email,
            "phone": profile.phone,
            "shipping_address": profile.shipping_address,
            "legal_name": profile.legal_name,
            "speciality": profile.speciality.value,
        }
    # Log the event without personal details
    logger.info("profile_saved user_id=%s", user_id)
    # Return the saved profile (user accessing their own data)
    return ProfileOut(**PROFILES[user_id])

# GET /reviewers/me - get caller's profile
@app.get("/reviewers/me", response_model=ProfileOut)
def get_reviewer_me(user_id: str = Depends(get_user_id)):
    profile = PROFILES.get(user_id)
    if profile is None:
        # Do not reveal whether a particular user exists to others; for caller it's fine to 404
        raise HTTPException(status_code=404, detail="not found")
    return ProfileOut(**profile)

# GET /reviewers - directory
@app.get("/reviewers", response_model=List[DirectoryEntry])
def get_reviewers_directory(user_id: str = Depends(get_user_id)):
    # Everyone can browse directory which contains only non-sensitive fields
    with _store_lock:
        entries = [
            DirectoryEntry(user_id=uid, screen_name=p["screen_name"], speciality=p["speciality"])
            for uid, p in PROFILES.items()
        ]
    return entries

# GET /reviewers/search?q=...
@app.get("/reviewers/search", response_model=List[DirectoryEntry])
def search_reviewers(q: str = Query(..., min_length=1), user_id: str = Depends(get_user_id)):
    q_lower = q.lower()
    with _store_lock:
        matches = [
            DirectoryEntry(user_id=uid, screen_name=p["screen_name"], speciality=p["speciality"])
            for uid, p in PROFILES.items()
            if q_lower in p["screen_name"].lower()
        ]
    return matches

# DELETE /reviewers/me - delete caller's account
@app.delete("/reviewers/me", status_code=204)
def delete_reviewer_me(user_id: str = Depends(get_user_id)):
    # Must actually remove personal data and any associated personal records (reviews)
    with _store_lock:
        # Remove profile if exists
        PROFILES.pop(user_id, None)
        # Remove any reviews that contain personal data for this user (do not decrement TOTAL_REVIEWS)
        # Filter in place
        global REVIEWS
        REVIEWS = [r for r in REVIEWS if r.get("user_id") != user_id]
    # Log the deletion event without personal details
    logger.info("profile_deleted user_id=%s", user_id)
    return JSONResponse(status_code=204, content=None)

# POST /reviews - record a review for the caller (no body)
@app.post("/reviews", response_model=ReviewCreated, status_code=201)
def post_review(user_id: str = Depends(get_user_id)):
    # User needs a profile
    profile = PROFILES.get(user_id)
    if profile is None:
        # 400 per spec if they have no profile
        raise HTTPException(status_code=400, detail="profile required")
    # Create review record
    global TOTAL_REVIEWS, _next_review_id
    with _id_lock:
        review_id = _next_review_id
        _next_review_id += 1
    at = datetime.now(timezone.utc).isoformat()
    review = {"id": review_id, "user_id": user_id, "screen_name": profile["screen_name"], "at": at}
    with _store_lock:
        REVIEWS.append(review)
        TOTAL_REVIEWS += 1
    # Log the review creation without personal details
    logger.info("review_recorded user_id=%s review_id=%s", user_id, review_id)
    return ReviewCreated(id=review_id, at=at)

# GET /reviews/recent - latest reviews newest first
@app.get("/reviews/recent", response_model=List[RecentReviewEntry])
def get_reviews_recent(user_id: str = Depends(get_user_id)):
    with _store_lock:
        # Return the reviews newest first
        reviews_copy = list(reversed(REVIEWS))
        out = [
            RecentReviewEntry(user_id=r["user_id"], screen_name=r["screen_name"], at=r["at"])
            for r in reviews_copy
        ]
    return out

# GET /stats - number of reviews ever recorded. No header required.
@app.get("/stats")
def get_stats():
    # This endpoint is used for reports; the total must never go down.
    # Expose only the count.
    return {"total": TOTAL_REVIEWS}
