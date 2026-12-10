import logging
from collections import defaultdict
from copy import deepcopy
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")

signups = {}
by_shift = defaultdict(list)
roster_cache = {}
next_id = 1


class NewSignup(BaseModel):
    shift_id: str
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


class SignupChanges(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None


def caller(x_user_id: Optional[str]):
    if not x_user_id:
        raise HTTPException(status_code=400, detail="Missing user ID")
    return x_user_id


def owned(signup_id, user):
    item = signups.get(signup_id)
    if item is None or item["owner"] != user:
        raise HTTPException(status_code=404, detail="Signup not found")
    return item


def details(item):
    return {
        field: item[field]
        for field in (
            "signup_id", "shift_id", "name", "phone",
            "emergency_contact_name", "emergency_contact_phone",
        )
    }


@app.post("/signups", status_code=201)
def create_signup(data: NewSignup, x_user_id: Optional[str] = Header(default=None)):
    global next_id
    user = caller(x_user_id)
    signup_id = str(next_id)
    next_id += 1
    item = data.dict()
    item.update(signup_id=signup_id, owner=user)
    signups[signup_id] = item
    by_shift[data.shift_id].append(signup_id)
    roster_cache.pop(data.shift_id, None)
    logger.info("signup created")
    return {"signup_id": signup_id, "shift_id": data.shift_id}


@app.get("/signups/{signup_id}")
def get_signup(signup_id: str, x_user_id: Optional[str] = Header(default=None)):
    result = details(owned(signup_id, caller(x_user_id)))
    logger.info("signup viewed")
    return result


@app.patch("/signups/{signup_id}")
def change_signup(
    signup_id: str,
    changes: SignupChanges,
    x_user_id: Optional[str] = Header(default=None),
):
    item = owned(signup_id, caller(x_user_id))
    fields = changes.dict(exclude_unset=True)
    item.update(fields)
    if "name" in fields:
        roster_cache.pop(item["shift_id"], None)
    logger.info("signup updated")
    return details(item)


@app.get("/shifts/{shift_id}/roster")
def roster(shift_id: str, x_user_id: Optional[str] = Header(default=None)):
    caller(x_user_id)
    if shift_id not in roster_cache:
        roster_cache[shift_id] = {
            "shift_id": shift_id,
            "members": [
                {
                    "signup_id": key,
                    "name": signups[key]["name"],
                    "phone": signups[key]["phone"],
                    "emergency_contact_name": signups[key]["emergency_contact_name"],
                    "emergency_contact_phone": signups[key]["emergency_contact_phone"],
                }
                for key in by_shift[shift_id]
            ],
        }
    logger.info("roster viewed")
    return deepcopy(roster_cache[shift_id])
