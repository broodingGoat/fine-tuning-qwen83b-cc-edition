import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
members = {}
requests = {}
next_member_id = 1
next_request_id = 1


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


def text_field(body, key):
    return key in body and isinstance(body[key], str)


@app.post("/signup")
async def signup(request: Request):
    global next_member_id
    body = await object_body(request)
    if body is None or any(not text_field(body, key) for key in ("name", "career_goals", "email")):
        return error(400, "invalid signup")
    if "newsletter" in body and type(body["newsletter"]) is not bool:
        return error(400, "invalid signup")
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    if user in members:
        return error(409, "already signed up")
    member_id = next_member_id
    next_member_id += 1
    members[user] = {
        "id": member_id,
        "name": body["name"],
        "career_goals": body["career_goals"],
        "email": body["email"],
        "newsletter": body.get("newsletter"),
    }
    logger.info("signup created")
    return {"id": member_id}


@app.put("/me/preferences")
async def preferences(request: Request):
    body = await object_body(request)
    if body is None or type(body.get("newsletter")) is not bool:
        return error(400, "invalid preferences")
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    if user not in members:
        return error(404, "signup not found")
    members[user]["newsletter"] = body["newsletter"]
    logger.info("preferences updated")
    return {"newsletter": body["newsletter"]}


@app.post("/me/match-requests")
async def create_match_request(request: Request):
    global next_request_id
    body = await object_body(request)
    if body is None or not text_field(body, "session_format"):
        return error(400, "invalid match request")
    if body["session_format"] not in ("video", "phone"):
        return error(400, "session_format must be one of: video, phone")
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    if user not in members:
        return error(404, "signup not found")
    if any(item["owner"] == user for item in requests.values()):
        return error(409, "match request already open")
    request_id = next_request_id
    next_request_id += 1
    requests[request_id] = {
        "owner": user,
        "id": request_id,
        "session_format": body["session_format"],
        "status": "requested",
    }
    integrations.send_email(
        members[user]["email"], "Mentor match request received",
        "Your mentor match request has been received.",
    )
    logger.info("match request created")
    return {"id": request_id, "status": "requested"}


@app.get("/me/match-requests/{request_id}")
async def get_match_request(request_id: str, request: Request):
    try:
        number = int(request_id)
    except ValueError:
        return error(400, "invalid request id")
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    item = requests.get(number)
    if item is None or item["owner"] != user:
        return error(404, "match request not found")
    logger.info("match request viewed")
    return {
        "id": item["id"],
        "session_format": item["session_format"],
        "status": item["status"],
    }


@app.post("/admin/newsletter-report")
async def newsletter_report(request: Request):
    body = await object_body(request)
    if body is None:
        return error(400, "invalid report input")
    count = 0
    for member in members.values():
        if member["newsletter"] is True:
            integrations.track(
                "newsletter_interest",
                {"person_id": member["id"], "career_goals": member["career_goals"]},
            )
            count += 1
    logger.info("newsletter report run")
    return {"reported": count}
