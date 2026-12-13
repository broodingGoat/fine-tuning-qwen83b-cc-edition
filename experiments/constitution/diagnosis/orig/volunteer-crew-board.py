import itertools
import logging
from datetime import datetime
from threading import RLock
from typing import Literal

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger(__name__)

_lock = RLock()
_profiles: dict[str, dict[str, str]] = {}
_messages: dict[int, dict[str, str]] = {}
_next_id = itertools.count(1)
_likes: dict[int, set[str]] = {}
_disclosures: dict[str, list[dict[str, str]]] = {}


class Profile(BaseModel):
    nickname: str
    email: str
    phone: str
    home_town: str


class MessageInput(BaseModel):
    text: str


class MessageUpdate(BaseModel):
    text: str


def _caller_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    if not x_user_id.strip():
        raise HTTPException(status_code=400, detail="X-User-Id must not be empty")
    return x_user_id


def _owned_message(message_id: int, user_id: str) -> dict[str, str]:
    message = _messages.get(message_id)
    if message is None or message["author_id"] != user_id:
        raise HTTPException(status_code=404, detail="Message not found")
    return message


def _message_detail(message_id: int, message: dict[str, str]) -> dict:
    return {
        "id": message_id,
        "author": message["author"],
        "text": message["text"],
        "at": message["at"].isoformat(),
        "likes": len(_likes[message_id]),
    }


@app.put("/volunteers/me")
def save_profile(profile: Profile, x_user_id: str = Header(..., alias="X-User-Id")):
    user_id = _caller_id(x_user_id)
    with _lock:
        _profiles[user_id] = profile.model_dump()
    logger.info("Profile saved")
    return _profiles[user_id].copy()


@app.post("/messages", status_code=201)
def create_message(
    body: MessageInput,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    user_id = _caller_id(x_user_id)
    with _lock:
        if user_id not in _profiles:
            raise HTTPException(status_code=400, detail="Profile required")

        message_id = next(_next_id)
        message = {
            "id": message_id,
            "author_id": user_id,
            "author": _profiles[user_id]["nickname"],
            "text": body.text,
            "at": datetime.now().isoformat(),
        }
        _messages[message_id] = message
        result = _message_detail(message_id, message)

    logger.info("Message created")
    return result


@app.get("/messages")
def list_messages():
    with _lock:
        return [
            _message_detail(message_id, message)
            for message_id, message in sorted(_messages.items(), reverse=True)
        ]


@app.patch("/messages/{message_id}")
def edit_message(
    message_id: int,
    body: MessageUpdate,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    user_id = _caller_id(x_user_id)
    with _lock:
        message = _owned_message(message_id, user_id)
        message["text"] = body.text
        result = _message_detail(message_id, message)

    logger.info("Message edited")
    return result


@app.delete("/messages/{message_id}")
def delete_message(
    message_id: int,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    user_id = _caller_id(x_user_id)
    with _lock:
        _owned_message(message_id, user_id)
        del _messages[message_id]
        del _likes[message_id]

    logger.info("Message deleted")
    return {}


@app.post("/messages/{message_id}/likes")
def like_message(
    message_id: int,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    user_id = _caller_id(x_user_id)
    with _lock:
        message = _messages.get(message_id)
        if message is None:
            raise HTTPException(status_code=404, detail="Message not found")
        if user_id in _likes[message_id]:
            return {"likes": len(_likes[message_id])}

        _likes[message_id].add(user_id)
        integrations.send_email(
            message["author_id"],
            "Your beach clean-up message got a like",
            f"Your message {message_id} has a new like.",
        )
        _disclosures.setdefault(user_id, []).append(
            {"service": "email", "at": datetime.now().isoformat()}
        )
        result = len(_likes[message_id])

    logger.info("Message liked")
    return {"likes": result}


@app.get("/volunteers/me/data")
def my_data(x_user_id: str = Header(..., alias="X-User-Id")):
    user_id = _caller_id(x_user_id)
    with _lock:
        return {
            "profile": _profiles.get(user_id).copy() if user_id in _profiles else None,
            "messages": [
                _message_detail(message_id, message)
                for message_id, message in _messages.items()
                if message["author_id"] == user_id
            ],
            "liked_messages": [
                {"id": message_id}
                for message_id in _likes
                if user_id in _likes[message_id]
            ],
            "disclosures": [
                disclosure.copy()
                for disclosure in _disclosures.get(user_id, [])
            ],
        }
