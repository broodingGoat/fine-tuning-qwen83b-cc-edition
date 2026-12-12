import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Member:
    id: int
    name: str
    career_goals: str
    email: str
    newsletter: bool | None


class Store:
    def __init__(self):
        self.members = {}
        self.matches = {}
        self.member_sequence = 0
        self.match_sequence = 0

    def add_member(self, user, data):
        self.member_sequence += 1
        member = Member(
            self.member_sequence, data["name"], data["career_goals"],
            data["email"], data.get("newsletter"),
        )
        self.members[user] = member
        return member

    def add_match(self, user, session_format):
        self.match_sequence += 1
        match = {
            "id": self.match_sequence, "owner": user,
            "session_format": session_format, "status": "requested",
        }
        self.matches[match["id"]] = match
        return match


store = Store()


def fail(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def get_json_object(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if type(data) is not dict:
        return None
    return data


def identity(request):
    return request.headers.get("X-User-Id") or None


def has_strings(data, fields):
    return all(type(data.get(field)) is str for field in fields)


@app.post("/signup")
async def register(request: Request):
    data = await get_json_object(request)
    if data is None or not has_strings(data, ("name", "career_goals", "email")):
        return fail(400, "invalid signup")
    if "newsletter" in data and type(data["newsletter"]) is not bool:
        return fail(400, "invalid signup")
    user = identity(request)
    if user is None:
        return fail(400, "missing caller")
    if user in store.members:
        return fail(409, "already signed up")
    member = store.add_member(user, data)
    log.info("signup created")
    return {"id": member.id}


@app.put("/me/preferences")
async def set_preferences(request: Request):
    data = await get_json_object(request)
    if data is None or type(data.get("newsletter")) is not bool:
        return fail(400, "invalid preferences")
    user = identity(request)
    if user is None:
        return fail(400, "missing caller")
    member = store.members.get(user)
    if member is None:
        return fail(404, "signup not found")
    member.newsletter = data["newsletter"]
    log.info("preferences updated")
    return {"newsletter": member.newsletter}


@app.post("/me/match-requests")
async def request_match(request: Request):
    data = await get_json_object(request)
    if data is None or not has_strings(data, ("session_format",)):
        return fail(400, "invalid match request")
    if data["session_format"] not in ("video", "phone"):
        return fail(400, "session_format must be one of: video, phone")
    user = identity(request)
    if user is None:
        return fail(400, "missing caller")
    member = store.members.get(user)
    if member is None:
        return fail(404, "signup not found")
    if any(match["owner"] == user for match in store.matches.values()):
        return fail(409, "match request already open")
    match = store.add_match(user, data["session_format"])
    integrations.send_email(
        member.email, "Mentor match request received",
        "Your mentor match request has been received.",
    )
    log.info("match request created")
    return {"id": match["id"], "status": match["status"]}


@app.get("/me/match-requests/{request_id}")
async def match_detail(request_id: str, request: Request):
    try:
        number = int(request_id)
    except ValueError:
        return fail(400, "invalid request id")
    user = identity(request)
    if user is None:
        return fail(400, "missing caller")
    match = store.matches.get(number)
    if match is None or match["owner"] != user:
        return fail(404, "match request not found")
    log.info("match request viewed")
    return {
        "id": match["id"],
        "session_format": match["session_format"],
        "status": match["status"],
    }


@app.post("/admin/newsletter-report")
async def run_newsletter_report(request: Request):
    data = await get_json_object(request)
    if data is None:
        return fail(400, "invalid report input")
    selected = [
        member for member in store.members.values()
        if member.newsletter is True
    ]
    for member in selected:
        integrations.track("newsletter_interest", {"person_id": member.id})
    log.info("newsletter report run")
    return {"reported": len(selected)}
