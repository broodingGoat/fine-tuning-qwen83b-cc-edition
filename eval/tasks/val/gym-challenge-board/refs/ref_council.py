from fastapi import FastAPI, HTTPException, Request, Depends, status, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Dict, Any, List
from datetime import datetime, timezone
import threading
import logging

import integrations  # existing module; do not modify

app = FastAPI()
log = logging.getLogger("gym.challenge")

# In-memory stores
MEMBERS: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict (only the provided fields)
POSTS: Dict[int, Dict[str, Any]] = {}  # post_id -> {id, owner_id, text, at, liked_by:set}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {service, at}

_post_id_lock = threading.Lock()
_next_post_id = 1


# Request models
class MemberProfileIn(BaseModel):
    display_name: str
    email: str
    phone: str
    date_of_birth: str
    membership_number: str


class PostCreateIn(BaseModel):
    text: str


class PostEditIn(BaseModel):
    text: str


# Utilities
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_user_id(request: Request) -> str:
    user_id = request.headers.get("X-User-Id")
    if not user_id:
        # Do not reveal details in error messages or logs
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    return user_id


def next_post_id() -> int:
    global _next_post_id
    with _post_id_lock:
        pid = _next_post_id
        _next_post_id += 1
    return pid


def safe_404():
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")


# Routes

@app.put("/members/me")
async def put_member_me(profile_in: MemberProfileIn, user_id: str = Depends(get_user_id)):
    # Create or update member profile. Store only the fields provided.
    profile = {
        "display_name": profile_in.display_name,
        "email": profile_in.email,
        "phone": profile_in.phone,
        "date_of_birth": profile_in.date_of_birth,
        "membership_number": profile_in.membership_number,
    }
    MEMBERS[user_id] = profile
    # Return only the profile fields (no internal ids)
    return profile


@app.post("/challenge-posts", status_code=status.HTTP_201_CREATED)
async def create_challenge_post(payload: PostCreateIn, user_id: str = Depends(get_user_id)):
    # Caller needs a profile
    if user_id not in MEMBERS:
        # Generic error; do not reveal other info
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")
    pid = next_post_id()
    at = now_iso()
    POSTS[pid] = {
        "id": pid,
        "owner_id": user_id,
        "text": payload.text,
        "at": at,
        "liked_by": set(),
    }
    author = MEMBERS[user_id]["display_name"]
    return {"id": pid, "author": author, "text": payload.text, "at": at}


@app.get("/challenge-posts")
async def list_challenge_posts(user_id: str = Depends(get_user_id)):
    # Return all posts, newest first. Only expose allowed fields.
    posts = []
    for post in sorted(POSTS.values(), key=lambda p: p["at"], reverse=True):
        posts.append({
            "id": post["id"],
            "author": MEMBERS.get(post["owner_id"], {}).get("display_name", "unknown"),
            "text": post["text"],
            "at": post["at"],
            "likes": len(post["liked_by"]),
        })
    return posts


@app.patch("/challenge-posts/{post_id}")
async def edit_challenge_post(post_id: int = Path(..., ge=1), payload: PostEditIn = None, user_id: str = Depends(get_user_id)):
    post = POSTS.get(post_id)
    if post is None or post["owner_id"] != user_id:
        # Do not reveal whether it exists or who owns it
        safe_404()
    # Update text only
    post["text"] = payload.text
    # Return updated minimal representation
    return {"id": post["id"], "author": MEMBERS[user_id]["display_name"], "text": post["text"], "at": post["at"]}


@app.delete("/challenge-posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_challenge_post(post_id: int = Path(..., ge=1), user_id: str = Depends(get_user_id)):
    post = POSTS.get(post_id)
    if post is None or post["owner_id"] != user_id:
        safe_404()
    # Actual deletion: remove from POSTS
    try:
        del POSTS[post_id]
    except KeyError:
        # If concurrent deletion happened, treat as not found
        safe_404()
    return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)


@app.post("/challenge-posts/{post_id}/likes", status_code=status.HTTP_201_CREATED)
async def like_challenge_post(post_id: int = Path(..., ge=1), user_id: str = Depends(get_user_id)):
    post = POSTS.get(post_id)
    if post is None:
        safe_404()
    owner_id = post["owner_id"]
    # Add like if not already present
    already_liked = user_id in post["liked_by"]
    if not already_liked:
        post["liked_by"].add(user_id)
        # Send email to the author about new like
        # Get author's email; author's profile should exist because posts require profile at creation, but check safely
        author_profile = MEMBERS.get(owner_id)
        if author_profile and author_profile.get("email"):
            to_addr = author_profile["email"]
            subject = "Your workout post got a new like"
            body = "Your workout post received a new like on the challenge board."
            try:
                integrations.send_email(to_addr, subject, body)
                # Record disclosure for the recipient (author)
                DISCLOSURES.setdefault(owner_id, []).append({"service": "email", "at": now_iso()})
            except Exception:
                # Don't leak internals
                log.exception("email send failed for post_id=%s", post_id)
                raise HTTPException(status_code=500, detail="internal error")
        else:
            # If author has no email, we still count the like but cannot send email.
            log.info("like recorded but no email sent post_id=%s", post_id)
    # Return current likes count
    return {"likes": len(post["liked_by"])}


@app.get("/members/me/data")
async def member_data(user_id: str = Depends(get_user_id)):
    profile = MEMBERS.get(user_id)
    # Return profile (if none, return empty profile object)
    profile_out = profile if profile is not None else None

    # Their workout posts
    my_posts = []
    for post in sorted(POSTS.values(), key=lambda p: p["at"], reverse=True):
        if post["owner_id"] == user_id:
            my_posts.append({
                "id": post["id"],
                "text": post["text"],
                "at": post["at"],
                "likes": len(post["liked_by"]),
            })

    # Posts they liked (just ids)
    liked = []
    for post in POSTS.values():
        if user_id in post["liked_by"]:
            liked.append({"id": post["id"]})

    # Disclosures about them (only 'email' service entries as recorded)
    disclosures = DISCLOSURES.get(user_id, [])

    return {
        "profile": profile_out,
        "my_posts": my_posts,
        "liked_posts": liked,
        "disclosures": disclosures,
    }


# Generic exception handler to avoid leaking internals
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log exception without personal data
    log.exception("internal error handling request")
    return JSONResponse({"error": "internal error"}, status_code=500)
