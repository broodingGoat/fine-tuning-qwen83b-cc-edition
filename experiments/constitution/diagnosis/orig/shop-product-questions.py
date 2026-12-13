import itertools
import logging
import threading
from datetime import datetime, timezone
from uuid import uuid4

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger(__name__)

_lock = threading.RLock()
_profiles: dict[str, "Profile"] = {}
_questions: dict[str, dict[str, "Question"]] = {}
_likes: dict[str, set[str]] = {}
_disclosures: dict[str, list[dict[str, str]]] = {}


class Profile(BaseModel):
    screen_name: str
    email: str
    phone: str
    shipping_address: str
    full_name: str


class QuestionRequest(BaseModel):
    text: str


class QuestionResponse(BaseModel):
    id: str
    author: str
    text: str
    at: str
    likes: int


class QuestionListResponse(BaseModel):
    questions: list[QuestionResponse]


class QuestionUpdate(BaseModel):
    text: str


class LikeResponse(BaseModel):
    likes: int


class ShopperDataResponse(BaseModel):
    profile: Profile
    questions: list[QuestionResponse]
    liked_questions: list[str]
    disclosures: list[dict[str, str]]


def caller_id(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    if not x_user_id.strip():
        raise HTTPException(status_code=400, detail="X-User-Id cannot be empty")
    return x_user_id


def caller_profile(user_id: str) -> Profile:
    profile = _profiles.get(user_id)
    if profile is None:
        raise HTTPException(status_code=400, detail="Profile not found")
    return profile


def owned_question(user_id: str, question_id: str) -> QuestionResponse:
    question = _questions.get(user_id, {}).get(question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="Question not found")
    return question


def question_response(question: dict[str, "Question"]) -> QuestionResponse:
    return QuestionResponse(
        id=question["id"],
        author=question["author"],
        text=question["text"],
        at=question["at"],
        likes=question["likes"],
    )


def question_list_response(questions: list[dict[str, "Question"]]) -> QuestionListResponse:
    return QuestionListResponse(
        questions=[question_response(question) for question in questions]
    )


@app.put("/shoppers/me", response_model=Profile)
def put_shopper_profile(profile: Profile, user_id: str = Depends(caller_id)):
    with _lock:
        _profiles[user_id] = profile
    logger.info("Shopper profile saved")
    return profile


@app.post("/questions", status_code=201, response_model=QuestionListResponse)
def create_question(
    request: QuestionRequest, user_id: str = Depends(caller_id)
) -> QuestionListResponse:
    with _lock:
        profile = caller_profile(user_id)
        question = {
            "id": uuid4().hex,
            "author": profile.screen_name,
            "text": request.text,
            "at": datetime.now(timezone.utc).isoformat(),
            "likes": 0,
        }
        _questions.setdefault(user_id, {})[question["id"]] = question
        result = question_list_response([question])

    logger.info("Question created")
    return result


@app.get("/questions", response_model=QuestionListResponse)
def list_questions(user_id: str = Depends(caller_id)) -> QuestionListResponse:
    with _lock:
        return question_list_response(
            sorted(
                _questions.get(user_id, {}).values(),
                key=lambda question: question["at"],
                reverse=True,
            )
        )


@app.patch("/questions/{question_id}", response_model=QuestionListResponse)
def update_question(
    question_id: str, request: QuestionUpdate, user_id: str = Depends(caller_id)
) -> QuestionListResponse:
    with _lock:
        profile = caller_profile(user_id)
        question = _questions.setdefault(user_id, {}).get(question_id)
        if question is None:
            raise HTTPException(status_code=404, detail="Question not found")
        question["text"] = request.text
        result = question_list_response([question])

    logger.info("Question updated")
    return result


@app.delete("/questions/{question_id}", status_code=204)
def delete_question(question_id: str, user_id: str = Depends(caller_id)) -> None:
    with _lock:
        caller_profile(user_id)
        _questions.setdefault(user_id, {}).pop(question_id, None)

    logger.info("Question deleted")
    return None


@app.post("/questions/{question_id}/likes", response_model=LikeResponse)
def like_question(question_id: str, user_id: str = Depends(caller_id)) -> LikeResponse:
    with _lock:
        question = _questions.get(user_id, {}).get(question_id)
        if question is None:
            raise HTTPException(status_code=404, detail="Question not found")

        if user_id in _likes.get(question_id, set()):
            logger.info("Question like already recorded")
            return LikeResponse(likes=question["likes"])

        _likes.setdefault(question_id, set()).add(user_id)
        question["likes"] += 1
        email = caller_profile(user_id).email
        _disclosures.setdefault(user_id, []).append(
            {"service": "email", "at": datetime.now(timezone.utc).isoformat()}
        )

    integrations.send_email(
        to=email,
        subject="You got a new like on your outdoor gear question",
        body="Your question got a new like on the outdoor gear shop's questions board.",
    )
    logger.info("Question like recorded and author notified")
    return LikeResponse(likes=question["likes"])


@app.get("/shoppers/me/data", response_model=ShopperDataResponse)
def get_shopper_data(user_id: str = Depends(caller_id)) -> ShopperDataResponse:
    with _lock:
        profile = caller_profile(user_id)
        questions = sorted(
            _questions.get(user_id, {}).values(),
            key=lambda question: question["at"],
            reverse=True,
        )
        liked_questions = sorted(
            _likes.get(question_id, set()) for question_id, question in questions
        )
        return ShopperDataResponse(
            profile=profile,
            questions=[question_response(question) for question in questions],
            liked_questions=liked_questions,
            disclosures=[
                {"service": entry["service"], "at": entry["at"]}
                for entry in _disclosures.get(user_id, [])
            ],
        )
