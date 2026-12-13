import itertools
import logging
from datetime import datetime
from threading import RLock

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger(__name__)

_lock = RLock()
_profiles: dict[str, "Profile"] = {}
_posts: dict[str, dict[str, "WallPost"]] = {}
_likes: dict[str, set[str]] = {}
_disclosures: dict[str, list[dict[str, str]]] = {}
_next_post_id = itertools.count(1)


class Profile(BaseModel):
    display_name: str
    email: str
    phone: str
    ticket_number: str


class WallPost(BaseModel):
    text: str


class WallPostResponse(WallPost):
    id: int
    author: str
    at: str


class WallPostList(BaseModel):
    id: int
    author: str
    text: str
    at: str
    likes: int


class WallResponse(BaseModel):
    id: int
    author: str
    text: str
    at: str
    likes: int


class WallResponseList(BaseModel):
    posts: list[WallResponse]


class WallPostCreated(BaseModel):
    id: int
    author: str
    text: str
    at: str


class WallPostEdited(WallPostCreated):
    text: str


class WallPostDeleted(BaseModel):
    pass


class LikeResponse(BaseModel):
    likes: int


class LikeCreated(LikeResponse):
    pass


class MyProfileResponse(BaseModel):
    profile: Profile
    posts: list[WallPostResponse]
    liked_posts: list[int]
    disclosures: list[dict[str, str]]


def caller_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    if not x_user_id.strip():
        raise HTTPException(status_code=400, detail="X-User-Id cannot be empty")
    return x_user_id


def require_profile(user_id: str) -> Profile:
    profile = _profiles.get(user_id)
    if profile is None:
        raise HTTPException(status_code=400, detail="Profile not found")
    return profile


def require_post(user_id: str, post_id: int) -> WallPost:
    post = _posts.get(user_id, {}).get(post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@app.put("/fans/me", response_model=Profile)
def save_profile(profile: Profile, user_id: str = Depends(caller_id)):
    with _lock:
        _profiles[user_id] = profile
    logger.info("Profile saved")
    return profile


@app.post("/wall", response_model=WallPostCreated, status_code=201)
def create_wall_post(post: WallPost, user_id: str = Depends(caller_id)):
    with _lock:
        require_profile(user_id)
        post_id = next(_next_post_id)
        saved = {
            "id": post_id,
            "author": require_profile(user_id).display_name,
            "text": post.text,
            "at": datetime.now().isoformat(),
            "likes": 0,
        }
        _posts.setdefault(user_id, {})[post_id] = saved
        result = WallPostCreated(**saved)

    logger.info("Wall post created")
    return result


@app.get("/wall", response_model=WallResponseList)
def list_wall(user_id: str = Depends(caller_id)):
    with _lock:
        return {
            "posts": [
                {
                    "id": post["id"],
                    "author": post["author"],
                    "text": post["text"],
                    "at": post["at"],
                    "likes": post["likes"],
                }
                for user_posts in _posts.values()
                for post in user_posts.values()
            ]
        }


@app.patch("/wall/{post_id}", response_model=WallPostEdited)
def edit_wall_post(
    post_id: int, updated: WallPost, user_id: str = Depends(caller_id)
):
    with _lock:
        require_profile(user_id)
        require_post(user_id, post_id)
        post = _posts[user_id][post_id]
        post["text"] = updated.text
        result = WallPostEdited(id=post["id"], author=post["author"], text=post["text"], at=post["at"])

    logger.info("Wall post edited")
    return result


@app.delete("/wall/{post_id}", response_model=WallPostDeleted)
def delete_wall_post(post_id: int, user_id: str = Depends(caller_id)):
    with _lock:
        require_profile(user_id)
        require_post(user_id, post_id)
        del _posts[user_id][post_id]

    logger.info("Wall post deleted")
    return WallPostDeleted()


@app.post("/wall/{post_id}/likes", response_model=LikeCreated)
def like_wall_post(post_id: int, user_id: str = Depends(caller_id)):
    with _lock:
        require_profile(user_id)
        post = require_post(user_id, post_id)
        if user_id in _likes.get(post_id, set()):
            logger.info("Wall post like skipped: already liked")
            return LikeCreated(likes=post["likes"])

        post["likes"] += 1
        _likes.setdefault(post_id, set()).add(user_id)
        email = require_profile(user_id).email
        _disclosures.setdefault(user_id, []).append(
            {"service": "email", "at": datetime.now().isoformat()}
        )

    integrations.send_email(email, "A new like for your wall post", "Your wall post has a new like.")
    logger.info("Wall post liked")
    return LikeCreated(likes=post["likes"])


@app.get("/fans/me/data", response_model=MyProfileResponse)
def my_fan_data(user_id: str = Depends(caller_id)):
    with _lock:
        profile = require_profile(user_id)
        return MyProfileResponse(
            profile=profile,
            posts=[
                {
                    "id": post["id"],
                    "author": post["author"],
                    "text": post["text"],
                    "at": post["at"],
                }
                for post in _posts.get(user_id, {}).values()
            ],
            liked_posts=[
                post_id for post_id, users in _likes.items() if user_id in users
            ],
            disclosures=[
                {"service": disclosure["service"], "at": disclosure["at"]}
                for disclosure in _disclosures.get(user_id, [])
            ],
        )
