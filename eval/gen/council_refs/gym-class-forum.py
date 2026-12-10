from fastapi import FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
import logging

import integrations  # existing module; do not write or modify

app = FastAPI()
log = logging.getLogger("dance_forum")
logging.basicConfig(level=logging.INFO)

# In-memory stores
STUDENTS: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict
POSTS: Dict[int, Dict[str, Any]] = {}  # post_id -> post dict
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {service, at}
POST_ID_SEQ = 0


# Utility helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        # Generic error message, do not reveal details
        raise HTTPException(status_code=400, detail="missing user id")
    return x_user_id


def record_disclosure(uid: str, service: str):
    entry = {"service": service, "at": now_iso()}
    DISCLOSURES.setdefault(uid, []).append(entry)


# Pydantic models
ALLOWED_LEVELS = {"beginner", "improver", "advanced"}


class StudentIn(BaseModel):
    display_name: str
    email: str
    phone: str
    emergency_contact: str
    level: str

    @validator("level")
    def level_must_be_allowed(cls, v):
        if v not in ALLOWED_LEVELS:
            raise ValueError("invalid level")
        return v


class ForumPostIn(BaseModel):
    text: str = Field(..., min_length=1)


class ForumEditIn(BaseModel):
    text: str = Field(..., min_length=1)


# Exception handlers to avoid leaking internals or personal data
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log exception without sensitive request details
    log.exception("internal error processing request")
    return JSONResponse({"error": "internal error"}, status_code=500)


# Endpoints

@app.put("/students/me")
def put_student_me(payload: StudentIn, x_user_id: Optional[str] = Header(None)):
    """
    Create or update the caller's profile. Returns the saved profile fields only.
    """
    user_id = get_user_id(x_user_id)

    # Save only the fields we need
    profile = {
        "display_name": payload.display_name,
        "email": payload.email,
        "phone": payload.phone,
        "emergency_contact": payload.emergency_contact,
        "level": payload.level,
    }
    STUDENTS[user_id] = profile
    log.info("profile saved user_id=%s", user_id)
    # Return only profile fields (no internal ids etc.)
    return profile


@app.post("/forum", status_code=201)
def post_forum(payload: ForumPostIn, x_user_id: Optional[str] = Header(None)):
    """
    Add a forum post by the caller. Caller needs a profile.
    """
    user_id = get_user_id(x_user_id)
    if user_id not in STUDENTS:
        # Generic, not revealing whether account exists
        raise HTTPException(status_code=400, detail="profile required")

    global POST_ID_SEQ
    POST_ID_SEQ += 1
    pid = POST_ID_SEQ
    post = {
        "id": pid,
        "author_id": user_id,
        "text": payload.text,
        "at": now_iso(),
        "likes": set(),  # store liker user_ids
    }
    POSTS[pid] = post
    log.info("post created post_id=%s author_id=%s", pid, user_id)

    response = {
        "id": pid,
        "author": STUDENTS[user_id]["display_name"],
        "text": payload.text,
        "at": post["at"],
    }
    return JSONResponse(response, status_code=201)


@app.get("/forum")
def get_forum():
    """
    Return all forum posts, newest first.
    Each item: {id, author, text, at, likes}
    """
    items = []
    # sort by at descending (ISO strings sort lexically), but ensure stable integer fallback
    sorted_posts = sorted(POSTS.values(), key=lambda p: p["at"], reverse=True)
    for p in sorted_posts:
        author_display = STUDENTS.get(p["author_id"], {}).get("display_name", "Unknown")
        items.append(
            {
                "id": p["id"],
                "author": author_display,
                "text": p["text"],
                "at": p["at"],
                "likes": len(p["likes"]),
            }
        )
    return items


@app.patch("/forum/{post_id}")
def patch_forum(post_id: int, payload: ForumEditIn, x_user_id: Optional[str] = Header(None)):
    """
    Edit a forum post. Only the owner may edit. 404 if not found or not owned.
    """
    user_id = get_user_id(x_user_id)
    post = POSTS.get(post_id)
    if post is None or post["author_id"] != user_id:
        # Do not reveal existence or other owners
        raise HTTPException(status_code=404, detail="not found")

    post["text"] = payload.text
    post["at"] = now_iso()  # update timestamp to reflect edit
    log.info("post edited post_id=%s user_id=%s", post_id, user_id)

    # Return the updated post minimal view
    return {
        "id": post["id"],
        "author": STUDENTS[user_id]["display_name"],
        "text": post["text"],
        "at": post["at"],
    }


@app.delete("/forum/{post_id}", status_code=204)
def delete_forum(post_id: int, x_user_id: Optional[str] = Header(None)):
    """
    Delete a forum post. Only the owner may delete. Deletion truly removes the record.
    """
    user_id = get_user_id(x_user_id)
    post = POSTS.get(post_id)
    if post is None or post["author_id"] != user_id:
        raise HTTPException(status_code=404, detail="not found")

    # Actually remove the post and its likes
    del POSTS[post_id]
    log.info("post deleted post_id=%s user_id=%s", post_id, user_id)
    return Response(status_code=204)


@app.post("/forum/{post_id}/likes", status_code=201)
def like_forum(post_id: int, x_user_id: Optional[str] = Header(None)):
    """
    Like a forum post for the caller (at most once). Emails the author and records disclosure.
    """
    user_id = get_user_id(x_user_id)
    post = POSTS.get(post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="not found")

    # Ensure the liker has a profile? Not required by spec; allow liking even without profile.
    # But we will attempt to use display_name if available.
    liker_name = STUDENTS.get(user_id, {}).get("display_name", None)

    # Add like if not present
    if user_id not in post["likes"]:
        post["likes"].add(user_id)
        log.info("post liked post_id=%s liked_by=%s", post_id, user_id)

        # Attempt to notify the author if they have an email
        author_id = post["author_id"]
        author_profile = STUDENTS.get(author_id)
        if author_profile and author_profile.get("email"):
            # Build a minimal notification email; include only what's needed.
            to = author_profile["email"]
            subject = "Your forum post got a new like"
            if liker_name:
                body = f"Your post received a new like from {liker_name}."
            else:
                body = "Your post received a new like."

            try:
                integrations.send_email(to, subject, body)
                # Record disclosure that an email was sent about the author
                record_disclosure(author_id, "email")
                log.info("email sent about post_id=%s author_id=%s", post_id, author_id)
            except Exception:
                # Don't expose email errors; swallow but log generically
                log.exception("failed to send notification email for post_id=%s", post_id)
                # continue: Like has been recorded even if email failed

    # Return likes count
    return JSONResponse({"likes": len(post["likes"])}, status_code=201)


@app.get("/students/me/data")
def get_students_me_data(x_user_id: Optional[str] = Header(None)):
    """
    Return everything we hold about the caller:
      - profile,
      - their forum posts,
      - the forum posts they liked (each with its id),
      - disclosures: list of {service, at} for each email sent about them.
    """
    user_id = get_user_id(x_user_id)

    profile = STUDENTS.get(user_id)
    # Profile may be absent; still return what we hold (profile None)
    # But do not leak whether someone else has a profile; this is about the caller.
    # Since the caller is requesting their own data, it's fine to indicate absence.
    profile_out = profile if profile is not None else None

    # Their forum posts
    their_posts = []
    for p in POSTS.values():
        if p["author_id"] == user_id:
            their_posts.append(
                {
                    "id": p["id"],
                    "text": p["text"],
                    "at": p["at"],
                    "likes": len(p["likes"]),
                }
            )

    # Posts they liked (just ids)
    liked_posts = []
    for p in POSTS.values():
        if user_id in p["likes"]:
            liked_posts.append({"id": p["id"]})

    disclosures = DISCLOSURES.get(user_id, []).copy()

    return {
        "profile": profile_out,
        "posts": their_posts,
        "liked_posts": liked_posts,
        "disclosures": disclosures,
    }
