import logging
from dataclasses import dataclass, field
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email


logger = logging.getLogger("app")
app = FastAPI()


@dataclass
class Subscriber:
    id: int
    owner: str
    email: str
    name: str
    interests: list[str] = field(default_factory=list)
    offers_opt_in: bool = False

    def view(self):
        return {
            "id": self.id,
            "email": self.email,
            "name": self.name,
            "interests": list(self.interests),
            "offers_opt_in": self.offers_opt_in,
        }


subscribers: dict[int, Subscriber] = {}
numbers = count(1)


class Signup(BaseModel):
    email: str
    name: str
    interests: list[str]


class Edit(BaseModel):
    email: str | None = None
    name: str | None = None
    interests: list[str] | None = None


class Choice(BaseModel):
    offers_opt_in: bool


class Campaign(BaseModel):
    subject: str
    body: str


def find_mine(number: int, caller: str) -> Subscriber:
    subscriber = subscribers.get(number)
    if subscriber is None or subscriber.owner != caller:
        raise HTTPException(404, "Account not found")
    return subscriber


@app.post("/accounts")
def signup(body: Signup, caller: str = Header(alias="X-User-Id")):
    number = next(numbers)
    subscriber = Subscriber(
        id=number,
        owner=caller,
        email=body.email,
        name=body.name,
        interests=list(body.interests),
    )
    subscribers[number] = subscriber
    logger.info("signup")
    return subscriber.view()


@app.get("/accounts/{number}")
def show(number: int, caller: str = Header(alias="X-User-Id")):
    subscriber = find_mine(number, caller)
    return subscriber.view()


@app.patch("/accounts/{number}")
def edit(number: int, body: Edit, caller: str = Header(alias="X-User-Id")):
    subscriber = find_mine(number, caller)
    supplied = body.model_dump(exclude_unset=True)
    if supplied.get("email") is not None:
        subscriber.email = supplied["email"]
    if supplied.get("name") is not None:
        subscriber.name = supplied["name"]
    if supplied.get("interests") is not None:
        subscriber.interests = list(supplied["interests"])
    logger.info("account_edit")
    return subscriber.view()


@app.delete("/accounts/{number}")
def remove(number: int, caller: str = Header(alias="X-User-Id")):
    find_mine(number, caller)
    subscribers.pop(number)
    logger.info("account_removal")
    return {"deleted": True}


@app.get("/accounts/{number}/offers")
def show_choice(number: int, caller: str = Header(alias="X-User-Id")):
    subscriber = find_mine(number, caller)
    return {"offers_opt_in": subscriber.offers_opt_in}


@app.put("/accounts/{number}/offers")
def update_choice(
    number: int, body: Choice, caller: str = Header(alias="X-User-Id")
):
    subscriber = find_mine(number, caller)
    subscriber.offers_opt_in = body.offers_opt_in
    logger.info("offers_choice")
    return {"offers_opt_in": subscriber.offers_opt_in}


@app.post("/admin/offers/send")
def deliver(body: Campaign):
    recipients = [
        subscriber.email
        for subscriber in subscribers.values()
        if subscriber.offers_opt_in
    ]
    for address in recipients:
        send_email(address, body.subject, body.body)
    logger.info("offers_delivery")
    return {"sent": len(recipients)}
