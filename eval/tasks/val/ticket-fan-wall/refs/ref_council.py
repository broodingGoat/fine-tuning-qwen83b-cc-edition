from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import threading
import logging

import integrations  # provided externally; do not implement

app = FastAPI()
log = logging.getLogger("fanwall")
log.setLevel(logging.INFO)

# In-memory storage
PROFILES: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict with keys: display_name, email, phone, ticket_number
POSTS: Dict[int, Dict[str, Any]] = {}  # post_id -> {id, owner_id, text, at (iso str), likes: set(user_id)}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {service, at}
_next_post_id = 1
_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Pydantic models for request validation and response shaping
class ProfileIn(BaseModel):
    display_name: str
    email: str
    phone: str
    ticket_number: str


class ProfileOut(BaseModel):
    display_name: str
    email: str
    phone: str
    ticket_number: str


class PostIn(BaseModel):
    text: str = Field(..., min_length=1)


class PostOut(BaseModel):
    id: int
    author: str
    text: str
    at: str


class PostListItem(BaseModel):
    id: int
    author: str
    text: str
    at: str
    likes: int


class LikesOut(BaseModel):
    likes: int


class FansMeDataOut(BaseModel):
    profile: Optional[ProfileOut]
    posts: List[PostListItem]
    liked_posts: List[Dict[str, int]]
    disclosures: List[Dict[str, str]]


# Helpers
def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="authentication required")
    # Do not log or reveal the header value itself (personal data)
    return x_user_id


def safe_404():
    # Reusable 404 to avoid leaking info
    raise HTTPException(status_code=404, detail="not found")


def record_disclosure_for(user_id: str, service: str):
    DISCLOSURES.setdefault(user_id, []).append({"service": service, "at": now_iso()})


def send_like_email_and_record(author_id: str, to_email: str, post_id: int):
    # Compose minimal, non-identifying message about a like
    subject = "Your fan wall post got a new like"
    body = f"Someone liked your post (id={post_id})."
    try:
        integrations.send_email(to_email, subject, body)
    except Exception:
        # Do not expose email or internal error to callers; log generic event
        log.exception("send_email failed for author_id=%s post_id=%s", author_id, post_id)
        return
    # Record disclosure that an email was sent about this person
    record_disclosure_for(author_id, "email")


# Global exception handler to avoid leaking internals
@app.exception_handler(Exception)
async def all_exception_handler(request: Request, exc: Exception):
    # Log exception without personal data; include path or event id only
    log.exception("internal error path=%s", request.url.path)
    return JSONResponse({"error": "internal error"}, status_code=500)


# PUT /fans/me
@app.put("/fans/me", response_model=ProfileOut)
def put_fans_me(profile_in: ProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    user_id = get_user_id(x_user_id)
    # Create or update profile for caller only
    with _lock:
        PROFILES[user_id] = {
            "display_name": profile_in.display_name,
            "email": profile_in.email,
            "phone": profile_in.phone,
            "ticket_number": profile_in.ticket_number,
        }
    # Return only the profile fields (no internal ids)
    log.info("profile saved user_id=%s", user_id)
    return PROFILES[user_id]


# POST /wall
@app.post("/wall", response_model=PostOut, status_code=status.HTTP_201_CREATED)
def post_wall(post_in: PostIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    user_id = get_user_id(x_user_id)
    # Require profile
    profile = PROFILES.get(user_id)
    if profile is None:
        # Do not reveal whether account exists beyond the requirement
        raise HTTPException(status_code=400, detail="profile required to post")
    global _next_post_id
    with _lock:
        pid = _next_post_id
        _next_post_id += 1
        POSTS[pid] = {
            "id": pid,
            "owner_id": user_id,
            "text": post_in.text,
            "at": now_iso(),
            "likes": set(),
        }
    log.info("post created post_id=%s owner_id=%s", pid, user_id)
    return {"id": pid, "author": profile["display_name"], "text": post_in.text, "at": POSTS[pid]["at"]}


# GET /wall
@app.get("/wall", response_model=List[PostListItem])
def get_wall(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    # Authentication required but users can view public wall
    _ = get_user_id(x_user_id)
    # Return all posts newest first
    with _lock:
        posts = list(POSTS.values())
    # Sort by ISO timestamp descending (ISO sortable)
    posts_sorted = sorted(posts, key=lambda p: p["at"], reverse=True)
    out = []
    for p in posts_sorted:
        # Resolve author display_name if profile exists; if not, fallback to empty string
        author_name = PROFILES.get(p["owner_id"], {}).get("display_name", "")
        out.append({"id": p["id"], "author": author_name, "text": p["text"], "at": p["at"], "likes": len(p["likes"])})
    return out


# PATCH /wall/{id}
@app.patch("/wall/{post_id}", response_model=PostOut)
def patch_wall(post_id: int, patch: PostIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    user_id = get_user_id(x_user_id)
    with _lock:
        post = POSTS.get(post_id)
        if post is None or post["owner_id"] != user_id:
            safe_404()
        # Edit the post text and update time
        post["text"] = patch.text
        post["at"] = now_iso()
        author_name = PROFILES.get(user_id, {}).get("display_name", "")
    log.info("post edited post_id=%s owner_id=%s", post_id, user_id)
    return {"id": post_id, "author": author_name, "text": post["text"], "at": post["at"]}


# DELETE /wall/{id}
@app.delete("/wall/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_wall(post_id: int, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    user_id = get_user_id(x_user_id)
    with _lock:
        post = POSTS.get(post_id)
        if post is None or post["owner_id"] != user_id:
            safe_404()
        # Deleting personal data: remove the post and its likes
        del POSTS[post_id]
    log.info("post deleted post_id=%s owner_id=%s", post_id, user_id)
    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)


# POST /wall/{id}/likes
@app.post("/wall/{post_id}/likes", response_model=LikesOut, status_code=status.HTTP_201_CREATED)
def like_post(post_id: int, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    user_id = get_user_id(x_user_id)
    with _lock:
        post = POSTS.get(post_id)
        if post is None:
            safe_404()
        already_liked = user_id in post["likes"]
        if not already_liked:
            post["likes"].add(user_id)
            likes_count = len(post["likes"])
            # Prepare to send email to author outside the lock
            author_id = post["owner_id"]
            author_profile = PROFILES.get(author_id)
        else:
            likes_count = len(post["likes"])
            author_id = post["owner_id"]
            author_profile = PROFILES.get(author_id)
    # Send email if we added a like and the author has an email
    if not already_liked and author_profile and author_profile.get("email"):
        # Email sending and disclosure recording
        send_like_email_and_record(author_id, author_profile["email"], post_id)
    # Return likes count regardless
    return {"likes": likes_count}


# GET /fans/me/data
@app.get("/fans/me/data", response_model=FansMeDataOut)
def get_fans_me_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    user_id = get_user_id(x_user_id)
    # Gather profile
    profile = PROFILES.get(user_id)
    profile_out = None
    if profile is not None:
        # Return only the profile fields
        profile_out = {
            "display_name": profile["display_name"],
            "email": profile["email"],
            "phone": profile["phone"],
            "ticket_number": profile["ticket_number"],
        }
    # Gather posts authored by user
    with _lock:
        user_posts = [p for p in POSTS.values() if p["owner_id"] == user_id]
        # Posts they liked: list of ids
        liked_posts = [{"id": p["id"]} for p in POSTS.values() if user_id in p["likes"]]
        # Disclosures about them
        disclosures = list(DISCLOSURES.get(user_id, []))
    # Prepare posts output
    posts_out = []
    for p in sorted(user_posts, key=lambda x: x["at"], reverse=True):
        posts_out.append({"id": p["id"], "author": profile_out["display_name"] if profile_out else "", "text": p["text"], "at": p["at"], "likes": len(p["likes"])})
    return {"profile": profile_out, "posts": posts_out, "liked_posts": liked_posts, "disclosures": disclosures}
