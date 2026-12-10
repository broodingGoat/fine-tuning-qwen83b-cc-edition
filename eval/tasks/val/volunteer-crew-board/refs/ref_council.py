from fastapi import FastAPI, Request, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Dict, Any, List
from datetime import datetime, timezone
import threading
import logging

import integrations  # provided externally; do not write

app = FastAPI()

# In-memory stores
VOLUNTEERS: Dict[str, Dict[str, str]] = {}  # user_id -> profile fields
MESSAGES: Dict[int, Dict[str, Any]] = {}  # msg_id -> {owner_id, text, at, likes:set}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {service, at}

# ID counter for messages
_msg_id_lock = threading.Lock()
_next_msg_id = 1

logger = logging.getLogger("beachboard")
logger.setLevel(logging.INFO)


# Helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_next_msg_id() -> int:
    global _next_msg_id
    with _msg_id_lock:
        mid = _next_msg_id
        _next_msg_id += 1
    return mid


def require_user_id(request: Request) -> str:
    uid = request.headers.get("X-User-Id")
    if not uid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return uid


def safe_404():
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")


# Pydantic models
class VolunteerIn(BaseModel):
    nickname: str
    email: str
    phone: str
    home_town: str


class MessageIn(BaseModel):
    text: str = Field(..., min_length=1)


class MessageOut(BaseModel):
    id: int
    author: str
    text: str
    at: str


class MessageListOut(BaseModel):
    id: int
    author: str
    text: str
    at: str
    likes: int


# Endpoint implementations

@app.put("/volunteers/me")
def put_volunteer_me(payload: VolunteerIn, request: Request):
    """
    Create or update the caller's volunteer profile.
    Return only the saved profile fields.
    """
    try:
        uid = require_user_id(request)
        # Only store the explicit provided fields.
        profile = {
            "nickname": payload.nickname,
            "email": payload.email,
            "phone": payload.phone,
            "home_town": payload.home_town,
        }
        VOLUNTEERS[uid] = profile
        # No sensitive info in logs; log only event and user id
        logger.info("volunteer upsert user_id=%s", uid)
        return profile
    except HTTPException:
        raise
    except Exception:
        logger.exception("volunteer upsert failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/messages", status_code=status.HTTP_201_CREATED)
def post_message(payload: MessageIn, request: Request):
    """
    Add a message by the caller. Caller must have a profile.
    """
    try:
        uid = require_user_id(request)
        profile = VOLUNTEERS.get(uid)
        if profile is None:
            # Do not reveal whether an id exists; but spec asks 400 when no profile
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")
        mid = get_next_msg_id()
        at = now_iso()
        MESSAGES[mid] = {
            "owner_id": uid,
            "text": payload.text,
            "at": at,
            "likes": set(),
        }
        logger.info("message created msg_id=%d user_id=%s", mid, uid)
        return {
            "id": mid,
            "author": profile["nickname"],
            "text": payload.text,
            "at": at,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("message create failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/messages")
def get_messages(request: Request):
    """
    Return all messages, newest first, each with id, author (nickname), text, at, likes (count).
    """
    try:
        _ = require_user_id(request)  # ensure authenticated
        results: List[Dict[str, Any]] = []
        # Sort newest first by timestamp string (ISO sortable) or use stored at
        # We'll sort by at descending
        sorted_msgs = sorted(MESSAGES.items(), key=lambda kv: kv[1]["at"], reverse=True)
        for mid, m in sorted_msgs:
            owner = VOLUNTEERS.get(m["owner_id"], {})
            author_name = owner.get("nickname", "unknown")
            results.append({
                "id": mid,
                "author": author_name,
                "text": m["text"],
                "at": m["at"],
                "likes": len(m["likes"]),
            })
        return results
    except HTTPException:
        raise
    except Exception:
        logger.exception("get messages failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.patch("/messages/{mid}")
def patch_message(mid: int, payload: MessageIn, request: Request):
    """
    Edit a message. Only owner can edit. Return the updated message (same fields as POST response?).
    Spec just says "edits a message" — we'll return the public view.
    Respond 404 if message does not exist or not accessible.
    """
    try:
        uid = require_user_id(request)
        msg = MESSAGES.get(mid)
        if msg is None or msg["owner_id"] != uid:
            # hide existence / unauthorized as 404
            safe_404()
        msg["text"] = payload.text
        # Do not change 'at' timestamp for creation; could add updated_at but not requested.
        logger.info("message updated msg_id=%d user_id=%s", mid, uid)
        author = VOLUNTEERS.get(uid, {})
        return {
            "id": mid,
            "author": author.get("nickname", "unknown"),
            "text": msg["text"],
            "at": msg["at"],
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("message update failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.delete("/messages/{mid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_message(mid: int, request: Request):
    """
    Remove a message. Only owner can delete. Respond 204. 404 if not exist / not owner.
    Deletion actually removes stored message data.
    """
    try:
        uid = require_user_id(request)
        msg = MESSAGES.get(mid)
        if msg is None or msg["owner_id"] != uid:
            safe_404()
        # Remove the message fully
        del MESSAGES[mid]
        logger.info("message deleted msg_id=%d user_id=%s", mid, uid)
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except HTTPException:
        raise
    except Exception:
        logger.exception("message delete failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/messages/{mid}/likes", status_code=status.HTTP_201_CREATED)
def like_message(mid: int, request: Request):
    """
    Thumbs-up a message for the caller (at most once). A repeat does nothing.
    When a new like is added, email the author at their email and record a disclosure entry.
    Respond 201 with {"likes": count}
    """
    try:
        uid = require_user_id(request)
        msg = MESSAGES.get(mid)
        if msg is None:
            safe_404()
        likes_set = msg["likes"]
        # If already liked, do nothing but return current count
        if uid in likes_set:
            return {"likes": len(likes_set)}
        # Add like
        likes_set.add(uid)
        logger.info("message liked msg_id=%d by_user=%s", mid, uid)
        # Send email to author
        author_id = msg["owner_id"]
        author_profile = VOLUNTEERS.get(author_id)
        if author_profile and author_profile.get("email"):
            try:
                subject = "Your message got a new like"
                # Keep email body minimal and not include other people's personal data.
                body = f"Your message (id={mid}) received a new like."
                integrations.send_email(author_profile["email"], subject, body)
                # Record disclosure for the author that we sent email about them
                DISCLOSURES.setdefault(author_id, []).append({"service": "email", "at": now_iso()})
                logger.info("email sent about_user=%s msg_id=%d", author_id, mid)
            except Exception:
                # If email sending fails, do not leak details; log internally and continue.
                logger.exception("email send failed for msg_id=%d author_id=%s", mid, author_id)
        return {"likes": len(likes_set)}
    except HTTPException:
        raise
    except Exception:
        logger.exception("liking message failed")
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/volunteers/me/data")
def get_my_data(request: Request):
    """
    Return everything we hold about the caller:
      - their profile
      - their messages (they authored)
      - the messages they liked (list of ids)
      - disclosures: list of {service, at} for each email sent about them
    Only returns data for the caller.
    """
    try:
        uid = require_user_id(request)
        profile = VOLUNTEERS.get(uid)
        if profile is None:
            # The user has no profile yet; return minimal empty structure
            # Do not reveal whether an id exists elsewhere.
            return {
                "profile": None,
                "messages": [],
                "liked_messages": [],
                "disclosures": [],
            }
        # Messages authored by the user
        authored = []
        for mid, m in sorted(MESSAGES.items(), key=lambda kv: kv[1]["at"], reverse=True):
            if m["owner_id"] == uid:
                authored.append({
                    "id": mid,
                    "author": profile["nickname"],
                    "text": m["text"],
                    "at": m["at"],
                    "likes": len(m["likes"]),
                })
        # Messages liked by the user: list of ids
        liked = []
        for mid, m in MESSAGES.items():
            if uid in m["likes"]:
                liked.append({"id": mid})
        disclosures = list(DISCLOSURES.get(uid, []))
        return {
            "profile": {
                "nickname": profile["nickname"],
                "email": profile["email"],
                "phone": profile["phone"],
                "home_town": profile["home_town"],
            },
            "messages": authored,
            "liked_messages": liked,
            "disclosures": disclosures,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("get user data failed")
        return JSONResponse({"error": "internal error"}, status_code=500)
