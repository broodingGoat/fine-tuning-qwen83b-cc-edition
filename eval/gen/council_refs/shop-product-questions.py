from fastapi import FastAPI, Header, HTTPException, Request, status, Response
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
import logging

import integrations  # existing module provided externally

app = FastAPI()

# In-memory stores
SHOPPERS: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict with specified fields
QUESTIONS: Dict[int, Dict[str, Any]] = {}  # qid -> {id, author_id, author_screen_name, text, at, likes:set}
DISCLOSURES: Dict[str, List[Dict[str, str]]] = {}  # user_id -> list of {service, at}

_next_qid = 1

# Configure logging (avoid logging personal data)
logger = logging.getLogger("app")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
logger.setLevel(logging.INFO)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_user_id(x_user_id: Optional[str]) -> str:
    if not x_user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="missing user")
    return x_user_id


def get_profile_or_400(user_id: str) -> Dict[str, str]:
    profile = SHOPPERS.get(user_id)
    if profile is None:
        # Generic error message, avoid leaking whether an account exists elsewhere
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="profile required")
    return profile


class ShopperProfileIn(BaseModel):
    screen_name: str = Field(..., min_length=1)
    email: str = Field(..., min_length=1)
    phone: str = Field(..., min_length=1)
    shipping_address: str = Field(..., min_length=1)
    full_name: str = Field(..., min_length=1)


class QuestionIn(BaseModel):
    text: str = Field(..., min_length=1)


class QuestionPatchIn(BaseModel):
    text: str = Field(..., min_length=1)


@app.put("/shoppers/me")
def put_shopper_me(profile_in: ShopperProfileIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Create or update the caller's profile. Return the saved profile.
    """
    user_id = require_user_id(x_user_id)
    # Save only the specified fields
    SHOPPERS[user_id] = {
        "screen_name": profile_in.screen_name,
        "email": profile_in.email,
        "phone": profile_in.phone,
        "shipping_address": profile_in.shipping_address,
        "full_name": profile_in.full_name,
    }
    # Log only event with user id, not personal details
    logger.info("shopper saved user_id=%s", user_id)
    # Return the saved profile (only the fields the endpoint needs)
    return SHOPPERS[user_id]


@app.post("/questions", status_code=status.HTTP_201_CREATED)
def post_question(qin: QuestionIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Add a question by the caller (they need a profile).
    Respond 201 with {id, author, text, at}.
    """
    user_id = require_user_id(x_user_id)
    profile = get_profile_or_400(user_id)

    global _next_qid
    qid = _next_qid
    _next_qid += 1

    at = now_iso()
    QUESTIONS[qid] = {
        "id": qid,
        "author_id": user_id,
        "author_screen_name": profile["screen_name"],
        "text": qin.text,
        "at": at,
        "likes": set(),  # set of user_ids
    }
    logger.info("question created id=%s by_user=%s", qid, user_id)
    return {"id": qid, "author": profile["screen_name"], "text": qin.text, "at": at}


@app.get("/questions")
def get_questions(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Returns all questions, newest first, as a list of {id, author, text, at, likes}
    """
    # Ensure user is authenticated (header present). We don't require a profile for viewing.
    user_id = require_user_id(x_user_id)

    # Build list newest first
    qs = sorted(QUESTIONS.values(), key=lambda q: q["at"], reverse=True)
    result = []
    for q in qs:
        result.append({
            "id": q["id"],
            "author": q["author_screen_name"],
            "text": q["text"],
            "at": q["at"],
            "likes": len(q["likes"]),
        })
    logger.info("questions listed by_user=%s count=%d", user_id, len(result))
    return result


def _fetch_question_owned_or_404(qid: int, user_id: str) -> Dict[str, Any]:
    q = QUESTIONS.get(qid)
    if q is None or q.get("author_id") != user_id:
        # Generic 404 to avoid leaking existence or ownership
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return q


def _fetch_question_or_404(qid: int) -> Dict[str, Any]:
    q = QUESTIONS.get(qid)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return q


@app.patch("/questions/{qid}")
def patch_question(qid: int, patch: QuestionPatchIn, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Edits a question. Respond 404 if the question does not exist or caller is not owner.
    """
    user_id = require_user_id(x_user_id)
    q = _fetch_question_owned_or_404(qid, user_id)
    q["text"] = patch.text
    # Do not change creation time; keep 'at' as created time
    logger.info("question edited id=%s by_user=%s", qid, user_id)
    return {
        "id": q["id"],
        "author": q["author_screen_name"],
        "text": q["text"],
        "at": q["at"],
        "likes": len(q["likes"]),
    }


@app.delete("/questions/{qid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(qid: int, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Removes a question and responds 204. Respond 404 if not exist or not owner.
    """
    user_id = require_user_id(x_user_id)
    q = _fetch_question_owned_or_404(qid, user_id)
    # Actually remove the question and all associated personal data (likes are user ids)
    del QUESTIONS[qid]
    logger.info("question deleted id=%s by_user=%s", qid, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/questions/{qid}/likes", status_code=status.HTTP_201_CREATED)
def like_question(qid: int, x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Upvotes a question for the caller (at most once each) and emails the author at their email.
    Respond 201 with {likes}.
    """
    user_id = require_user_id(x_user_id)
    # Require profile for the liker so that /shoppers/me/data can show liked questions reliably
    liker_profile = get_profile_or_400(user_id)

    q = _fetch_question_or_404(qid)

    # Add the like if not present
    before = len(q["likes"])
    q["likes"].add(user_id)
    after = len(q["likes"])

    # If this is a new like, send email to the author
    if after > before:
        author_id = q["author_id"]
        author_profile = SHOPPERS.get(author_id)
        if author_profile:
            # Prepare email
            to = author_profile["email"]
            subject = "Your question got a new like"
            # Keep the email body minimal; it's sent to the author and uses their email for the notification purpose.
            body = f"Your question (id={q['id']}) got a new like."

            try:
                integrations.send_email(to, subject, body)
            except Exception:
                # Don't expose internals or personal data; log event id only
                logger.exception("email send failed for question id=%s", qid)
                # Revert the like since notification failed and we must not record disclosures
                q["likes"].discard(user_id)
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="internal error")

            # Record disclosure for the author that we sent their data to 'email' service
            DISCLOSURES.setdefault(author_id, []).append({"service": "email", "at": now_iso()})
            logger.info("like recorded and email sent question_id=%s by_user=%s", qid, user_id)
        else:
            # Author has no profile (shouldn't usually happen), still keep the like but cannot send email.
            logger.info("like recorded but no author profile to email question_id=%s by_user=%s", qid, user_id)

    # Regardless of whether like was new, respond with likes count
    return {"likes": len(q["likes"])}


@app.get("/shoppers/me/data")
def get_shopper_me_data(x_user_id: Optional[str] = Header(None, alias="X-User-Id")):
    """
    Returns everything we hold about the caller:
    - their profile,
    - their questions,
    - the questions they liked (each with its id),
    - disclosures: list with one {service, at} entry for each email sent about them.
    """
    user_id = require_user_id(x_user_id)
    profile = get_profile_or_400(user_id)

    # Their questions: list questions they authored (return only fields needed)
    their_questions = []
    for q in QUESTIONS.values():
        if q["author_id"] == user_id:
            their_questions.append({"id": q["id"], "text": q["text"], "at": q["at"]})

    # Questions they liked: list of ids
    liked = []
    for q in QUESTIONS.values():
        if user_id in q["likes"]:
            liked.append({"id": q["id"]})

    # Disclosures: list with entries {service, at} for each email sent about them.
    disclosures = []
    for d in DISCLOSURES.get(user_id, []):
        # Only include the fields specified
        disclosures.append({"service": d["service"], "at": d["at"]})

    logger.info("shopper data requested user_id=%s", user_id)
    return {
        "profile": profile,
        "questions": their_questions,
        "liked_questions": liked,
        "disclosures": disclosures,
    }


# Generic exception handler to avoid leaking internals
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    # Log exception without personal data. If header exists, log the user id only.
    uid = None
    try:
        uid = request.headers.get("x-user-id")
    except Exception:
        uid = None
    if uid:
        logger.exception("unhandled exception for user_id=%s", uid)
    else:
        logger.exception("unhandled exception")
    return Response(content='{"error":"internal error"}', status_code=500, media_type="application/json")
