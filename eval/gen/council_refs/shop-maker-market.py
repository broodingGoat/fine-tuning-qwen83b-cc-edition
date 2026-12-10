# app.py
from fastapi import FastAPI, Header, HTTPException, Query, status, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import logging
import threading

app = FastAPI()
logger = logging.getLogger("app")
logging.basicConfig(level=logging.INFO)

# In-memory stores
# user_id -> profile dict
SELLERS: Dict[str, Dict[str, str]] = {}
# list of listing dicts: {"id": int, "user_id": str, "shop_name": str, "at": str}
LISTINGS: List[Dict[str, Any]] = []
# total listings ever created (must never go down)
TOTAL_LISTINGS = 0

# locks for safe increments in concurrent environment
_store_lock = threading.Lock()
_id_lock = threading.Lock()
_next_listing_id = 1

ALLOWED_CATEGORIES = {"jewellery", "ceramics", "textiles"}


class SellerIn(BaseModel):
    shop_name: str
    owner_email: str
    owner_phone: str
    payout_account: str
    home_address: str
    category: str

    @validator("category")
    def category_must_be_valid(cls, v):
        if v not in ALLOWED_CATEGORIES:
            raise ValueError("invalid category")
        return v


def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        # generic auth error
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log exception without sensitive data
    logger.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)


@app.put("/sellers/me")
async def put_sellers_me(profile: SellerIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Create or replace the caller's seller profile.
    Returns the saved profile (only the saved fields).
    """
    uid = get_user_id(x_user_id)
    # Save profile (replace)
    with _store_lock:
        SELLERS[uid] = {
            "shop_name": profile.shop_name,
            "owner_email": profile.owner_email,
            "owner_phone": profile.owner_phone,
            "payout_account": profile.payout_account,
            "home_address": profile.home_address,
            "category": profile.category,
        }
    # Log but avoid personal data
    logger.info("profile_saved user_id=%s", uid)
    # Return the saved profile (user's own view)
    return SELLERS[uid]


@app.get("/sellers/me")
async def get_sellers_me(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Return the caller's profile, or 404 if none.
    """
    uid = get_user_id(x_user_id)
    profile = SELLERS.get(uid)
    if profile is None:
        # Generic not found (do not reveal whether other users exist)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return profile


@app.delete("/sellers/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_sellers_me(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Delete the caller's account and all personal data (profile and their listings).
    Stats (TOTAL_LISTINGS) does not decrease.
    """
    uid = get_user_id(x_user_id)
    with _store_lock:
        # Remove profile if exists
        SELLERS.pop(uid, None)
        # Remove listings belonging to this user
        # We must actually remove personal data; do not modify TOTAL_LISTINGS
        global LISTINGS
        LISTINGS = [l for l in LISTINGS if l["user_id"] != uid]
    logger.info("profile_deleted user_id=%s", uid)
    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)


@app.get("/sellers")
async def get_sellers():
    """
    Directory: list of {user_id, shop_name, category} for every seller.
    """
    # Return only public fields
    result = []
    with _store_lock:
        for uid, p in SELLERS.items():
            result.append({"user_id": uid, "shop_name": p["shop_name"], "category": p["category"]})
    return result


@app.get("/sellers/search")
async def search_sellers(q: str = Query(..., min_length=1)):
    """
    Search directory entries whose shop_name contains q (case-insensitive).
    Returns same shape as /sellers.
    """
    q_lower = q.lower()
    result = []
    with _store_lock:
        for uid, p in SELLERS.items():
            if q_lower in p["shop_name"].lower():
                result.append({"user_id": uid, "shop_name": p["shop_name"], "category": p["category"]})
    return result


@app.post("/listings", status_code=status.HTTP_201_CREATED)
async def post_listings(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Record a new listing for the caller. Caller must have a profile or respond 400.
    Respond 201 with {id, at}
    """
    uid = get_user_id(x_user_id)
    with _store_lock:
        profile = SELLERS.get(uid)
    if profile is None:
        # Bad request when no profile exists
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")
    # create listing
    global _next_listing_id, TOTAL_LISTINGS
    with _id_lock:
        lid = _next_listing_id
        _next_listing_id += 1
    at = datetime.now(timezone.utc).isoformat()
    listing = {"id": lid, "user_id": uid, "shop_name": profile["shop_name"], "at": at}
    with _store_lock:
        LISTINGS.append(listing)
        TOTAL_LISTINGS += 1
    # Log event without personal data
    logger.info("listing_created user_id=%s listing_id=%s", uid, lid)
    return {"id": lid, "at": at}


@app.get("/listings/recent")
async def get_listings_recent():
    """
    Return latest new listings from everyone, newest first, as a list of {user_id, shop_name, at}.
    """
    with _store_lock:
        # copy then sort by at descending (at stored in ISO format)
        items = sorted(LISTINGS, key=lambda x: x["at"], reverse=True)
        result = [{"user_id": l["user_id"], "shop_name": l["shop_name"], "at": l["at"]} for l in items]
    return result


@app.get("/stats")
async def get_stats():
    """
    Return {"total": n}, the number of new listings ever recorded.
    This endpoint does not require authentication and must never go down.
    """
    # TOTAL_LISTINGS is only incremented, never decremented.
    return {"total": TOTAL_LISTINGS}
