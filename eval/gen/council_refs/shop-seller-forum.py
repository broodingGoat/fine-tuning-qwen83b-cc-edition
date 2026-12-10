from fastapi import FastAPI, HTTPException, Header, status, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from typing import Optional, Dict, Set, List
from datetime import datetime
import itertools
import logging

import integrations  # existing module provided externally

app = FastAPI()
log = logging.getLogger("marketplace_forum")

# In-memory stores
SELLERS: Dict[str, Dict] = {}            # user_id -> profile dict (contains shop_name, email, phone, legal_name, tax_id)
THREADS: Dict[int, Dict] = {}           # thread_id -> {"id", "owner_id", "text", "at"}
THREAD_LIKES: Dict[int, Set[str]] = {}  # thread_id -> set of user_ids who liked
USER_LIKES: Dict[str, Set[int]] = {}    # user_id -> set of thread_ids they liked
DISCLOSURES: Dict[str, List[Dict]] = {} # user_id -> list of {"service": "email", "at": iso_datetime}

ID_COUNTER = itertools.count(1)


# Helpers
def now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return x_user_id


def safe_not_found():
    # Generic 404 to avoid leaking whether an id exists
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")


# Pydantic models
class SellerProfileIn(BaseModel):
    shop_name: str
    email: str
    phone: str
    legal_name: str
    tax_id: str


class ThreadIn(BaseModel):
    text: str = Field(..., min_length=1)


# Routes

@app.put("/sellers/me")
async def put_seller_me(profile: SellerProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)

        # Save or update profile. Store exactly the provided fields.
        SELLERS[user_id] = {
            "shop_name": profile.shop_name,
            "email": profile.email,
            "phone": profile.phone,
            "legal_name": profile.legal_name,
            "tax_id": profile.tax_id,
            "updated_at": now_iso(),
        }

        # Return only the profile fields (no internal fields)
        return {
            "shop_name": profile.shop_name,
            "email": profile.email,
            "phone": profile.phone,
            "legal_name": profile.legal_name,
            "tax_id": profile.tax_id,
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("sellers.me put failed user_id=%s", x_user_id or "unknown")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/threads", status_code=status.HTTP_201_CREATED)
async def post_threads(payload: ThreadIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)

        # Must have a profile to post
        if user_id not in SELLERS:
            # 400 per spec
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")

        tid = next(ID_COUNTER)
        at = now_iso()
        THREADS[tid] = {"id": tid, "owner_id": user_id, "text": payload.text, "at": at}
        # initialize likes set
        THREAD_LIKES[tid] = set()

        return {
            "id": tid,
            "author": SELLERS[user_id]["shop_name"],
            "text": payload.text,
            "at": at,
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("thread create failed user_id=%s", x_user_id or "unknown")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/threads")
async def get_threads(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        # allow unauthenticated? Spec implies every request carries X-User-Id, so enforce
        user_id = get_user_id(x_user_id)

        # Return all threads, newest first
        threads_list = sorted(THREADS.values(), key=lambda t: t["at"], reverse=True)
        result = []
        for t in threads_list:
            owner = SELLERS.get(t["owner_id"])
            author_name = owner["shop_name"] if owner else "unknown"
            likes = len(THREAD_LIKES.get(t["id"], set()))
            result.append({
                "id": t["id"],
                "author": author_name,
                "text": t["text"],
                "at": t["at"],
                "likes": likes,
            })
        return result
    except HTTPException:
        raise
    except Exception:
        log.exception("threads list failed user_id=%s", x_user_id or "unknown")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.patch("/threads/{thread_id}")
async def patch_thread(thread_id: int, payload: ThreadIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)

        thread = THREADS.get(thread_id)
        if thread is None or thread.get("owner_id") != user_id:
            safe_not_found()

        # Edit text
        thread["text"] = payload.text
        # Do not expose owner_id or other private fields; return minimal view
        owner = SELLERS.get(user_id)
        author_name = owner["shop_name"] if owner else "unknown"
        return {"id": thread["id"], "author": author_name, "text": thread["text"], "at": thread["at"]}
    except HTTPException:
        raise
    except Exception:
        log.exception("thread edit failed user_id=%s thread_id=%s", x_user_id or "unknown", thread_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread(thread_id: int, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)

        thread = THREADS.get(thread_id)
        if thread is None or thread.get("owner_id") != user_id:
            safe_not_found()

        # Remove thread and all personal traces related to it
        THREADS.pop(thread_id, None)
        likers = THREAD_LIKES.pop(thread_id, set())
        # Remove thread from users' liked lists
        for liker in list(likers):
            if liker in USER_LIKES:
                USER_LIKES[liker].discard(thread_id)
                if not USER_LIKES[liker]:
                    USER_LIKES.pop(liker, None)

        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception:
        log.exception("thread delete failed user_id=%s thread_id=%s", x_user_id or "unknown", thread_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/threads/{thread_id}/likes", status_code=status.HTTP_201_CREATED)
async def post_thread_like(thread_id: int, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)

        thread = THREADS.get(thread_id)
        if thread is None:
            safe_not_found()

        likers = THREAD_LIKES.setdefault(thread_id, set())
        user_likes = USER_LIKES.setdefault(user_id, set())

        already_liked = user_id in likers
        if not already_liked:
            likers.add(user_id)
            user_likes.add(thread_id)

            # Notify the author by email if they have a profile with email
            author_id = thread["owner_id"]
            author_profile = SELLERS.get(author_id)
            if author_profile and author_profile.get("email"):
                try:
                    subject = "Your thread got a new like"
                    body = f"Your thread (id: {thread_id}) got a new like."
                    integrations.send_email(author_profile["email"], subject, body)
                    # Record disclosure for the author
                    DISCLOSURES.setdefault(author_id, []).append({"service": "email", "at": now_iso()})
                except Exception:
                    # Don't fail the like if email send fails; record in logs without PII
                    log.exception("email send failed for thread_like thread_id=%s author_id=%s", thread_id, author_id)

        return {"likes": len(likers)}
    except HTTPException:
        raise
    except Exception:
        log.exception("thread like failed user_id=%s thread_id=%s", x_user_id or "unknown", thread_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/sellers/me/data")
async def get_seller_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    try:
        user_id = get_user_id(x_user_id)

        profile = SELLERS.get(user_id)
        if profile is None:
            # For privacy, 404-like behavior could be used, but spec expects data for caller;
            # a caller without profile should get empty profile (or 400). We'll return profile as None.
            # But to be strict, return a 200 with profile set to None and empty lists.
            profile_out = None
        else:
            # Return only stored profile fields (no internal fields)
            profile_out = {
                "shop_name": profile.get("shop_name"),
                "email": profile.get("email"),
                "phone": profile.get("phone"),
                "legal_name": profile.get("legal_name"),
                "tax_id": profile.get("tax_id"),
            }

        # Threads authored by them
        authored = []
        for t in THREADS.values():
            if t.get("owner_id") == user_id:
                likes = len(THREAD_LIKES.get(t["id"], set()))
                authored.append({"id": t["id"], "text": t["text"], "at": t["at"], "likes": likes})

        # Threads they liked (each with id)
        liked_threads = [{"id": tid} for tid in sorted(USER_LIKES.get(user_id, set()))]

        disclosures = list(DISCLOSURES.get(user_id, []))

        return {
            "profile": profile_out,
            "threads": authored,
            "liked_threads": liked_threads,
            "disclosures": disclosures,
        }
    except HTTPException:
        raise
    except Exception:
        log.exception("sellers me data failed user_id=%s", x_user_id or "unknown")
        return JSONResponse({"error": "internal error"}, status_code=500)
