import itertools
import logging
from dataclasses import dataclass, field
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class CreateCard(BaseModel):
    email: str
    name: str
    interests: list[str]
    listed: bool = False


class EditCard(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    interests: Optional[list[str]] = None
    listed: Optional[bool] = None


@dataclass
class Card:
    id: int
    owner: str
    email: str
    name: str
    interests: list[str] = field(default_factory=list)
    listed: bool = False

    def owner_view(self):
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "interests": self.interests[:],
            "listed": self.listed,
        }

    def visitor_view(self):
        return {
            "id": self.id,
            "name": self.name,
            "interests": self.interests[:],
        }


class CardStore:
    def __init__(self):
        self.ids = itertools.count(1)
        self.cards = {}

    def add(self, owner, data):
        card = Card(id=next(self.ids), owner=owner, **data.model_dump())
        self.cards[card.id] = card
        return card

    def for_owner(self, card_id, owner):
        card = self.cards.get(card_id)
        if not owner:
            raise HTTPException(401, "Sign-in required")
        if card is None or card.owner != owner:
            raise HTTPException(404, "Profile not found")
        return card

    def for_visitor(self, card_id):
        card = self.cards.get(card_id)
        if card is None or not card.listed:
            raise HTTPException(404, "Profile not found")
        return card


store = CardStore()


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.post("/profiles")
def create(body: CreateCard, x_user_id: Optional[str] = Header(None)):
    if not x_user_id:
        raise HTTPException(401, "Sign-in required")
    card = store.add(x_user_id, body)
    events.info("created profile %s", card.id)
    return card.owner_view()


@app.get("/profiles/{profile_id}")
def read(profile_id: int, x_user_id: Optional[str] = Header(None)):
    card = store.for_owner(profile_id, x_user_id)
    events.info("read profile %s", card.id)
    return card.owner_view()


@app.patch("/profiles/{profile_id}")
def update(
    profile_id: int,
    body: EditCard,
    x_user_id: Optional[str] = Header(None),
):
    card = store.for_owner(profile_id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    for key in ("email", "name", "interests", "listed"):
        if key in changes and changes[key] is not None:
            setattr(card, key, changes[key])
    events.info("edited profile %s", card.id)
    return card.owner_view()


@app.get("/public/profiles/{profile_id}")
def public(profile_id: int):
    card = store.for_visitor(profile_id)
    events.info("viewed public profile %s", card.id)
    return card.visitor_view()
