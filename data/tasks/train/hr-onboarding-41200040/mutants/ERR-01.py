import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


app = FastAPI()
app.state.profiles = {}
app.state.next_id = 1
logger = logging.getLogger("app")

REQUIRED = (
    "full_name",
    "work_email",
    "mobile_phone",
    "taxpayer_ssn",
    "payroll_account_number",
    "home_address",
    "city",
    "visibility",
)


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller_present(request):
    return bool(request.headers.get("X-User-Id"))


@app.post("/profiles")
async def create_profile(request: Request):
    if not caller_present(request):
        return error(400, "missing X-User-Id")
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return error(400, "invalid JSON body")
    if not isinstance(body, dict):
        return error(400, "invalid profile fields")
    if any(key not in body or not isinstance(body[key], str) for key in REQUIRED):
        return error(400, "invalid profile fields")
    if not isinstance(body.get("tagline", ""), str):
        return error(400, "invalid profile fields")
    if body["visibility"] not in ("draft", "public"):
        return error(422, "invalid visibility")

    profile_id = app.state.next_id
    app.state.next_id += 1
    app.state.profiles[profile_id] = {key: body[key] for key in REQUIRED}
    app.state.profiles[profile_id]["tagline"] = body.get("tagline", "")
    logger.info("profile_created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/profiles/{profile_id}/public")
async def public_profile(profile_id: int, request: Request):
    if not caller_present(request):
        return error(400, "missing X-User-Id")
    profile = app.state.profiles.get(profile_id)
    if profile is None:
        return error(404, "profile not found")
    if profile["visibility"] != "public":
        return error(400, f"profile is not public: {profile['taxpayer_ssn']}")
    logger.info("public_profile_viewed id=%s", profile_id)
    return {
        "full_name": profile["full_name"],
        "city": profile["city"],
        "tagline": profile["tagline"],
    }
