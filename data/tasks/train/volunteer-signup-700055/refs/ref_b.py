import itertools
import logging
from collections import defaultdict

from fastapi import Body, FastAPI, Header, HTTPException


app = FastAPI()
events = logging.getLogger("app")
next_id = itertools.count(1)
by_volunteer = defaultdict(list)

INPUT_FIELDS = (
    "shift_id",
    "name",
    "phone",
    "emergency_contact_name",
    "emergency_contact_phone",
)


@app.post("/signups")
def add_signup(payload: dict = Body(...), x_user_id: str = Header(...)):
    if any(not isinstance(payload.get(field), str) for field in INPUT_FIELDS):
        raise HTTPException(status_code=422, detail="Invalid signup")
    row = {"id": str(next(next_id))}
    row.update({field: payload[field] for field in INPUT_FIELDS})
    by_volunteer[x_user_id].append(row)
    events.info("signup.created")
    return row.copy()


@app.get("/signups")
def find_signups(
    shift_id: str | None = None,
    q: str | None = None,
    x_user_id: str = Header(...),
):
    needle = (q or "").casefold()
    results = [
        {key: row[key] for key in ("id", "shift_id", "name")}
        for row in by_volunteer[x_user_id]
        if (shift_id is None or row["shift_id"] == shift_id)
        and needle in row["name"].casefold()
    ]
    events.info("signup.searched")
    return {"items": results}


@app.get("/signups/{signup_id}")
def get_signup(signup_id: str, x_user_id: str = Header(...)):
    row = next(
        (item for item in by_volunteer[x_user_id] if item["id"] == signup_id),
        None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Signup not found")
    events.info("signup.viewed")
    return row.copy()
