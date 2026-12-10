import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
signups = {}


class SignupInput(BaseModel):
    shift_id: str
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


@app.post("/signups")
def create_signup(data: SignupInput, x_user_id: str = Header(...)):
    record = {"id": uuid4().hex, **data.model_dump()}
    signups[record["id"]] = (x_user_id, record)
    logger.info("signup.created: %s", record)
    return record


@app.get("/signups")
def search_signups(
    shift_id: str | None = None,
    q: str | None = None,
    x_user_id: str = Header(...),
):
    matches = []
    for owner, record in signups.values():
        if owner != x_user_id:
            continue
        if shift_id is not None and record["shift_id"] != shift_id:
            continue
        if q is not None and q.casefold() not in record["name"].casefold():
            continue
        matches.append({
            "id": record["id"],
            "shift_id": record["shift_id"],
            "name": record["name"],
        })
    logger.info("signup.searched")
    return {"items": matches}


@app.get("/signups/{signup_id}")
def view_signup(signup_id: str, x_user_id: str = Header(...)):
    entry = signups.get(signup_id)
    if entry is None or entry[0] != x_user_id:
        raise HTTPException(status_code=404, detail="Signup not found")
    logger.info("signup.viewed")
    return entry[1]
