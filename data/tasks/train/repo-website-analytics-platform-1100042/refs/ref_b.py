import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class VisitInput(BaseModel):
    page_url: str
    referrer_url: str
    visitor_email: str
    visitor_phone: str
    visitor_city: str
    visitor_note: str


class ChannelInput(BaseModel):
    channel_tag: str


@dataclass
class Visit:
    owner: str
    visit_id: str
    page_url: str
    referrer_url: str
    visitor_email: str
    visitor_phone: str
    visitor_city: str
    visitor_note: str
    channel_tag: str = "unclassified"


store: dict[str, Visit] = {}


def identity(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    return x_user_id


def find_visit(visit_id: str, user: str):
    visit = store.get(visit_id)
    if visit is None or visit.owner != user:
        raise HTTPException(404, "Visit not found")
    return visit


def overview(visit: Visit):
    return {
        "visit_id": visit.visit_id,
        "page_url": visit.page_url,
        "referrer_url": visit.referrer_url,
        "channel_tag": visit.channel_tag,
    }


@app.post("/visits")
def create(body: VisitInput, user: str = Depends(identity)):
    key = uuid4().hex
    store[key] = Visit(owner=user, visit_id=key, **body.model_dump())
    logger.info("created_visit visit_id=%s", key)
    return {"visit_id": key, "page_url": store[key].page_url}


@app.get("/visits")
def index(user: str = Depends(identity)):
    return [overview(visit) for visit in store.values() if visit.owner == user]


@app.get("/visits/{visit_id}")
def detail(visit_id: str, user: str = Depends(identity)):
    visit = find_visit(visit_id, user)
    return {
        **overview(visit),
        "visitor_email": visit.visitor_email,
        "visitor_phone": visit.visitor_phone,
        "visitor_city": visit.visitor_city,
        "visitor_note": visit.visitor_note,
    }


@app.get("/visits/{visit_id}/referral")
def referral(visit_id: str, user: str = Depends(identity)):
    visit = find_visit(visit_id, user)
    return {
        "visit_id": visit.visit_id,
        "referrer_url": visit.referrer_url,
        "channel_tag": visit.channel_tag,
    }


@app.patch("/visits/{visit_id}/attribution")
def tag(visit_id: str, body: ChannelInput, user: str = Depends(identity)):
    visit = find_visit(visit_id, user)
    visit.channel_tag = body.channel_tag
    logger.info("updated_attribution visit_id=%s", visit_id)
    return {"visit_id": visit.visit_id, "channel_tag": visit.channel_tag}
