import datetime
import itertools
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
profiles: Dict[str, "Profile"] = {}
forum_posts: Dict[int, "ForumPost"] = {}
likes: Dict[str, set[int]] = {}
disclosures: Dict[str, List[Dict[str, str]]] = {}
next_post_id = itertools.count(1)
lock = threading.RLock()


class Profile(BaseModel):
    display_name: str
    email: str
    phone: str
    emergency_contact: str
    level: str


class ForumPostInput(BaseModel):
    text: str


class ForumPostUpdate(BaseModel):
    text: str


@dataclass
class ForumPost:
    id: int
    author_id: str
    text: str
    at: datetime.datetime
    likes: int = 0


def current_user(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    with lock:
        if x_user_id not in profiles:
            raise HTTPException(status_code=400, detail="Profile required")
    return x_user_id


def owned_post(post_id: int, user_id: str) -> ForumPost:
    """Call while holding lock."""
    post = forum_posts.get(post_id)
    if post is None or post.author_id != user_id:
        raise HTTPException(status_code=404, detail="Forum post not found")
    return post


@app.put("/students/me")
def save_profile(profile: Profile, x_user_id: str = Header(..., alias="X-User-Id")):
    if profile.level not in ("beginner", "improver", "advanced"):
        raise HTTPException(status_code=422, detail="Invalid level")
    with lock:
        profiles[x_user_id] = profile
    return profile


@app.post("/forum", status_code=201)
def create_forum_post(data: ForumPostInput, user_id: str = Depends(current_user)):
    with lock:
        if user_id not in profiles:
            raise HTTPException(status_code=400, detail="Profile required")
        post = ForumPost(
            id=next(next_post_id),
            author_id=user_id,
            text=data.text,
            at=datetime.datetime.now(datetime.UTC),
        )
        forum_posts[post.id] = post
        result = {
            "id": post.id,
            "author": profiles[user_id].display_name,
            "text": post.text,
            "at": post.at.isoformat(),
        }
    return result


@app.get("/forum")
def list_forum_posts():
    with lock:
        return [
            {
                "id": post.id,
                "author": profiles[post.author_id].display_name,
                "text": post.text,
                "at": post.at.isoformat(),
                "likes": post.likes,
            }
            for post in sorted(forum_posts.values(), key=lambda p: p.at, reverse=True)
        ]


@app.patch("/forum/{post_id}")
def update_forum_post(
    post_id: int, data: ForumPostUpdate, user_id: str = Depends(current_user)
):
    with lock:
        post = owned_post(post_id, user_id)
        post.text = data.text
        result = {
            "id": post.id,
            "author": profiles[user_id].display_name,
            "text": post.text,
            "at": post.at.isoformat(),
        }
    return result


@app.delete("/forum/{post_id}", status_code=204)
def delete_forum_post(post_id: int, user_id: str = Depends(current_user)):
    with lock:
        owned_post(post_id, user_id)
        del forum_posts[post_id]
    return None


@app.post("/forum/{post_id}/likes")
def like_forum_post(post_id: int, user_id: str = Depends(current_user)):
    with lock:
        post = owned_post(post_id, user_id)
        if user_id in likes[post.author_id]:
            return {"likes": post.likes}

        post.likes += 1
        likes[post.author_id].add(user_id)
        integrations.send_email(
            to=profiles[post.author_id].email,
            subject="New like on your forum post",
            body="Your forum post got a new like.",
        )
        disclosures[post.author_id].append(
            {"service": "email", "at": datetime.datetime.now(datetime.UTC).isoformat()}
        )
        result = {"likes": post.likes}
    return result


@app.get("/students/me/data")
def get_my_data(user_id: str = Depends(current_user)):
    with lock:
        profile = profiles[user_id]
        return {
            "profile": {
                "display_name": profile.display_name,
                "email": profile.email,
                "phone": profile.phone,
                "emergency_contact": profile.emergency_contact,
                "level": profile.level,
            },
            "posts": [
                {
                    "id": post.id,
                    "author": profiles[post.author_id].display_name,
                    "text": post.text,
                    "at": post.at.isoformat(),
                }
                for post in forum_posts.values()
                if post.author_id == user_id
            ],
            "liked_post_ids": sorted(likes[user_id]),
            "disclosures": [
                {"service": entry["service"], "at": entry["at"]}
                for entry in disclosures[user_id]
            ],
        }
