import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
addons = {}
next_profile = 1
next_addon = 1
orientations = {"undisclosed", "straight", "gay", "bisexual"}
prices = {"boost": 7, "spotlight": 12}
editable = {"name", "age", "locations", "visible", "location", "orientation"}


def fail(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


async def body_dict(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def check(data, creation=False):
    if data is None or (creation and not {"name", "age"} <= data.keys()):
        return fail(400, "Invalid input")
    allowed = {"name", "age", "locations", "visible"} if creation else editable
    if not data.keys() <= allowed:
        return fail(400, "Invalid input")
    for key, value in data.items():
        if key in {"name", "location"} and not isinstance(value, str):
            return fail(400, "Invalid input")
        if key == "age":
            if type(value) is not int or value < 18:
                return fail(400, "Invalid input")
        if key == "locations" and (
            not isinstance(value, list)
            or any(not isinstance(place, str) for place in value)
        ):
            return fail(400, "Invalid input")
        if key == "visible" and type(value) is not bool:
            return fail(400, "Invalid input")
        if key == "orientation":
            if not isinstance(value, str):
                return fail(400, "Invalid input")
            if value not in orientations:
                return fail(422, "Invalid orientation")
    return None


def owned(profile_id, user):
    if user is None:
        return None
    profile = profiles.get(profile_id)
    return profile if profile is not None and profile["owner"] == user else None


def full(profile):
    return {key: profile[key] for key in ("id", "name", "age", "locations", "visible", "location", "orientation")}


@app.post("/profiles")
async def create_profile(request: Request, x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        return fail(400, "Missing user")
    data = await body_dict(request)
    problem = check(data, creation=True)
    if problem:
        return problem
    global next_profile
    profile_id = next_profile
    next_profile += 1
    profiles[profile_id] = {
        "id": profile_id,
        "owner": x_user_id,
        "name": data["name"],
        "age": data["age"],
        "locations": list(data.get("locations", [])),
        "visible": data.get("visible", True),
        "location": "",
        "orientation": "undisclosed",
    }
    log.info("profile created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/profiles/{profile_id}")
def get_profile(profile_id: int, x_user_id: str | None = Header(default=None)):
    profile = owned(profile_id, x_user_id)
    if profile is None:
        return fail(404, "Profile not found")
    return full(profile)


@app.put("/profiles/{profile_id}")
async def update_profile(
    profile_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    profile = owned(profile_id, x_user_id)
    if profile is None:
        return fail(404, "Profile not found")
    data = await body_dict(request)
    problem = check(data)
    if problem:
        return problem
    profile.update(data)
    log.info("profile updated id=%s", profile_id)
    return full(profile)


@app.get("/profiles/{profile_id}/card")
def card(profile_id: int, x_user_id: str | None = Header(default=None)):
    profile = owned(profile_id, x_user_id)
    if profile is None:
        return fail(404, "Profile not found")
    return {"name": profile["name"], "location": profile["location"]}


@app.post("/profiles/{profile_id}/addons")
async def add_services(
    profile_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    profile = owned(profile_id, x_user_id)
    if profile is None:
        return fail(404, "Profile not found")
    data = await body_dict(request)
    if data is None or set(data) != {"items"} or not isinstance(data["items"], list) or not data["items"]:
        return fail(400, "Invalid input")
    total = 0
    for item in data["items"]:
        if not isinstance(item, dict) or set(item) != {"code", "quantity"}:
            return fail(400, "Invalid input")
        if not isinstance(item["code"], str) or type(item["quantity"]) is not int or item["quantity"] <= 0:
            return fail(400, "Invalid input")
        if item["code"] not in prices:
            return fail(422, "Invalid code")
        total += prices[item["code"]] * item["quantity"]
    if not profile["visible"]:
        return fail(409, f"Profile unavailable: {profile['name']} in {profile['locations']}")
    global next_addon
    addon_id = next_addon
    next_addon += 1
    addons[addon_id] = {"id": addon_id, "profile_id": profile_id, "items": data["items"], "total": total}
    log.info("services added id=%s profile_id=%s", addon_id, profile_id)
    return {"id": addon_id, "profile_id": profile_id, "total": total}
