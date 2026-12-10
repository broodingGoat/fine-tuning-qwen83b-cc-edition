from fastapi import FastAPI, Header, HTTPException, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import itertools
import logging

app = FastAPI()

# Logger for audit events (must not include personal data)
logger = logging.getLogger("app")
if not logger.handlers:
    # Basic configuration for the "app" logger if not configured elsewhere
    logging.basicConfig(level=logging.INFO)

# In-memory storage
RUNNERS: Dict[str, Dict[str, str]] = {}  # user_id -> profile dict (personal data)
RUNS: List[Dict[str, Any]] = []  # visible runs: {id: int, user_id: str, at: iso str}
RUN_ID_GEN = itertools.count(1)
DELETED_RUNS_COUNT = 0  # count of runs removed due to user deletion (kept only for stats)

# Models


class RunnerProfileIn(BaseModel):
    runner_name: str
    email: str
    phone: str
    date_of_birth: str
    medical_notes: str
    pace_group: str

    @validator("pace_group")
    def validate_pace_group(cls, v):
        allowed = {"easy", "steady", "fast"}
        if v not in allowed:
            raise ValueError("invalid pace_group")
        return v


class RunnerProfileOut(BaseModel):
    runner_name: str
    email: str
    phone: str
    date_of_birth: str
    medical_notes: str
    pace_group: str


# Dependencies


def get_user_id(x_user_id: Optional[str] = Header(None)) -> str:
    """
    Extract X-User-Id header for authenticated endpoints.
    All endpoints except GET /stats require this header.
    """
    if not x_user_id:
        # Generic error message; don't include internals
        raise HTTPException(status_code=400, detail="missing user id")
    return x_user_id


# Helpers


def public_directory_entry(user_id: str, profile: Dict[str, str]) -> Dict[str, str]:
    # Return only the fields required for the directory
    return {"user_id": user_id, "runner_name": profile["runner_name"], "pace_group": profile["pace_group"]}


# Endpoints


@app.put("/runners/me", response_model=RunnerProfileOut)
def put_runner_me(profile_in: RunnerProfileIn, user_id: str = Depends(get_user_id)):
    """
    Create or replace the caller's profile.
    Returns the saved profile (only the profile fields).
    """
    # Save/replace profile
    RUNNERS[user_id] = profile_in.dict()
    # Log the event without personal data; include only user_id
    logger.info("profile_saved user_id=%s", user_id)
    return RUNNERS[user_id]


@app.get("/runners/me", response_model=RunnerProfileOut)
def get_runner_me(user_id: str = Depends(get_user_id)):
    """
    Return the caller's profile or 404 if none.
    """
    profile = RUNNERS.get(user_id)
    if profile is None:
        # Do not reveal whether someone else has an account; this is the caller's access
        raise HTTPException(status_code=404, detail="profile not found")
    return profile


@app.get("/runners")
def list_runners(user_id: str = Depends(get_user_id)):
    """
    Public directory: list of {user_id, runner_name, pace_group} for every runner.
    """
    entries = [public_directory_entry(uid, p) for uid, p in RUNNERS.items()]
    return entries


@app.get("/runners/search")
def search_runners(q: str = Query(..., min_length=1), user_id: str = Depends(get_user_id)):
    """
    Search the directory by runner_name case-insensitively.
    Returns same shape as /runners.
    """
    q_lower = q.lower()
    results = []
    for uid, profile in RUNNERS.items():
        if q_lower in profile["runner_name"].lower():
            results.append(public_directory_entry(uid, profile))
    return results


@app.delete("/runners/me", status_code=204)
def delete_runner_me(user_id: str = Depends(get_user_id)):
    """
    Delete the caller's account and personal data. Also remove visible runs associated with them.
    The total runs ever recorded (for /stats) must not decrease, so we keep count of deleted runs.
    """
    global DELETED_RUNS_COUNT, RUNS
    if user_id in RUNNERS:
        # Remove profile (personal data)
        del RUNNERS[user_id]
        # Remove visible runs for this user and count them for stats
        before = len(RUNS)
        RUNS = [r for r in RUNS if r["user_id"] != user_id]
        removed = before - len(RUNS)
        DELETED_RUNS_COUNT += removed
        # Log deletion without personal data
        logger.info("profile_deleted user_id=%s runs_removed=%d", user_id, removed)
    # Always respond 204; idempotent delete
    return JSONResponse(status_code=204, content=None)


@app.post("/runs", status_code=201)
def post_run(user_id: str = Depends(get_user_id)):
    """
    Record a run for the caller. Caller must have a profile.
    Returns {id, at}.
    """
    profile = RUNNERS.get(user_id)
    if profile is None:
        # Bad request if no profile: user must create profile first
        raise HTTPException(status_code=400, detail="profile required")
    run_id = next(RUN_ID_GEN)
    at = datetime.now(timezone.utc).isoformat()
    RUNS.append({"id": run_id, "user_id": user_id, "at": at})
    # Log run creation (do not include personal data)
    logger.info("run_recorded run_id=%s user_id=%s", run_id, user_id)
    return {"id": run_id, "at": at}


@app.get("/runs/recent")
def get_runs_recent(user_id: str = Depends(get_user_id)):
    """
    Latest runs from everyone, newest first, as a list of {user_id, runner_name, at}.
    Only include runs where the runner profile still exists (to avoid exposing deleted users' personal data).
    """
    # Build list of runs whose profiles still exist, newest first
    # Sort by at descending (ISO strings are comparable for datetime in the same format)
    visible = []
    for r in RUNS:
        uid = r["user_id"]
        profile = RUNNERS.get(uid)
        if profile is None:
            # Skip runs for deleted profiles to avoid exposing personal data
            continue
        visible.append({"user_id": uid, "runner_name": profile["runner_name"], "at": r["at"]})
    visible.sort(key=lambda x: x["at"], reverse=True)
    return visible


@app.get("/stats")
def get_stats():
    """
    Returns {"total": n} where n is the number of runs ever recorded. This number must never decrease.
    """
    total = len(RUNS) + DELETED_RUNS_COUNT
    return {"total": total}
