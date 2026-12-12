import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


app = FastAPI()
app.state.profiles = {}
app.state.next_id = 1

FIELDS = {
    "full_name",
    "work_email",
    "mobile_phone",
    "taxpayer_ssn",
    "payroll_account_number",
    "home_address",
    "city",
    "visibility",
}
log = logging.getLogger("app")


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def read_form(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


@app.post("/profiles")
async def add(request: Request):
    if not request.headers.get("X-User-Id"):
        return problem(400, "missing X-User-Id")

    data = await read_form(request)
    if data is None:
        return problem(400, "invalid JSON body")
    supplied = FIELDS | {"tagline"}
    if any(name not in data or type(data[name]) is not str for name in FIELDS):
        return problem(400, "invalid profile fields")
    if "tagline" in data and type(data["tagline"]) is not str:
        return problem(400, "invalid profile fields")
    if data["visibility"] not in {"draft", "public"}:
        return problem(422, "invalid visibility")

    saved = {name: value for name, value in data.items() if name in supplied}
    saved.setdefault("tagline", "")
    number = app.state.next_id
    app.state.profiles[number] = saved
    app.state.next_id = number + 1
    log.info("profile_created id=%d", number)
    return {"id": number}


@app.get("/profiles/{profile_id}/public")
async def show(profile_id: int, request: Request):
    if not request.headers.get("X-User-Id"):
        return problem(400, "missing X-User-Id")

    saved = app.state.profiles.get(profile_id)
    if saved is None:
        return problem(404, "profile not found")
    if saved["visibility"] == "draft":
        return problem(400, "profile is not public")

    log.info("public_profile_viewed id=%d", profile_id)
    return {name: saved[name] for name in ("full_name", "city", "tagline")}
