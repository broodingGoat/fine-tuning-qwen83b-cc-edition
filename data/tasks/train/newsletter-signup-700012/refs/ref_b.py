import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import track

app = FastAPI()
log = logging.getLogger("app")
entries: dict[int, dict] = {}
next_id = 1


class Fields(BaseModel):
    email: str
    name: str
    interests: list[str]


def identity(x_user_id: str | None = Header(default=None)):
    if x_user_id is None or not x_user_id.strip():
        raise HTTPException(401, "Authentication required")
    return x_user_id


def find(number: int, user: str):
    entry = entries.get(number)
    if not entry or entry["user"] != user:
        raise HTTPException(404, "Subscription not found")
    return entry


def full(entry: dict):
    return {
        "id": entry["id"],
        "email": entry["email"],
        "name": entry["name"],
        "interests": list(entry["interests"]),
    }


@app.post("/subscriptions")
def add(fields: Fields, user: str = Depends(identity)):
    global next_id
    number = next_id
    next_id += 1
    entries[number] = {
        "user": user,
        "id": number,
        "email": fields.email,
        "name": fields.name,
        "interests": list(fields.interests),
    }
    log.info("created subscription %d", number)
    return full(entries[number])


@app.get("/subscriptions")
def browse(
    query: str = "", interest: str = "", user: str = Depends(identity)
):
    matched = []
    for entry in entries.values():
        if entry["user"] != user:
            continue
        if query and not any(
            query.casefold() in entry[key].casefold() for key in ("name", "email")
        ):
            continue
        if interest and interest.casefold() not in {
            topic.casefold() for topic in entry["interests"]
        }:
            continue
        matched.append(
            {
                "id": entry["id"],
                "name": entry["name"],
                "interests": list(entry["interests"]),
            }
        )
    count = len(matched)
    track("subscription_search", {"matches": count})
    log.info("searched subscriptions; matches=%d", count)
    return {"items": matched, "count": count}


@app.get("/subscriptions/{subscription_id}")
def read(subscription_id: int, user: str = Depends(identity)):
    return full(find(subscription_id, user))


@app.patch("/subscriptions/{subscription_id}")
def edit(subscription_id: int, fields: Fields, user: str = Depends(identity)):
    entry = find(subscription_id, user)
    entry["email"] = fields.email
    entry["name"] = fields.name
    entry["interests"] = list(fields.interests)
    log.info("updated subscription %d", subscription_id)
    return full(entry)


@app.delete("/subscriptions/{subscription_id}")
def remove(subscription_id: int, user: str = Depends(identity)):
    find(subscription_id, user)
    entries.pop(subscription_id)
    log.info("deleted subscription %d", subscription_id)
    return {"deleted": True}
