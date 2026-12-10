import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
next_id = count(1)
signups = {}
summaries = {}


class NewSignup(BaseModel):
    shift_id: str
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


class SignupChanges(BaseModel):
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


def owned(signup_id, user_id):
    row = signups.get(signup_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Signup not found")
    return row


def build(shift_id):
    matching = [row for row in signups.values() if row["shift_id"] == shift_id]
    total = len(matching)
    summaries[shift_id] = total
    integrations.track(
        "shift_summary_built",
        {
            "shift_id": shift_id,
            "signup_count": total,
            "signups": [dict(row) for row in matching],
        },
    )
    logger.info("summary built for shift %s", shift_id)
    return total


@app.post("/signups")
def create_signup(data: NewSignup, user_id: str = Header(alias="X-User-Id")):
    signup_id = str(next(next_id))
    signups[signup_id] = {"owner": user_id, **data.model_dump()}
    summaries.pop(data.shift_id, None)
    logger.info("signup created")
    return {"signup_id": signup_id, "shift_id": data.shift_id}


@app.get("/signups/{signup_id}")
def read_signup(signup_id: str, user_id: str = Header(alias="X-User-Id")):
    row = owned(signup_id, user_id)
    logger.info("signup viewed")
    return {
        "signup_id": signup_id,
        **{key: value for key, value in row.items() if key != "owner"},
    }


@app.put("/signups/{signup_id}")
def update_signup(
    signup_id: str,
    data: SignupChanges,
    user_id: str = Header(alias="X-User-Id"),
):
    row = owned(signup_id, user_id)
    row.update(data.model_dump())
    summaries.pop(row["shift_id"], None)
    logger.info("signup updated")
    return {"signup_id": signup_id, "shift_id": row["shift_id"]}


@app.get("/shifts/{shift_id}/summary")
def shift_summary(shift_id: str):
    if shift_id in summaries:
        logger.info("summary cache hit for shift %s", shift_id)
        return {
            "shift_id": shift_id,
            "signup_count": summaries[shift_id],
            "cached": True,
        }
    return {"shift_id": shift_id, "signup_count": build(shift_id), "cached": False}


@app.post("/admin/shifts/{shift_id}/refresh")
def refresh_summary(shift_id: str):
    return {"shift_id": shift_id, "signup_count": build(shift_id), "cached": True}
