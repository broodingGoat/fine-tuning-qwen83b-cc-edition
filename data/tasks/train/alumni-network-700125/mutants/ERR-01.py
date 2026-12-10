import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.alumni = {}
log = logging.getLogger("app")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


def required_profile_id(x_user_id):
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        alumni_id = int(x_user_id)
    except ValueError:
        raise HTTPException(status_code=401, detail="Authentication required")
    if alumni_id not in app.state.alumni:
        raise HTTPException(status_code=404, detail="Not found")
    return alumni_id


@app.post("/admin/alumni")
def add_alumnus(body: dict):
    expected = {
        "alumni_id": int,
        "name": str,
        "class_year": int,
        "employer": str,
        "contact_email": str,
        "reunion_phone": str,
        "profile_note": str,
    }
    if any(
        key not in body or type(body[key]) is not field_type
        for key, field_type in expected.items()
    ):
        raise HTTPException(status_code=400, detail="Invalid request")
    if not 1900 <= body["class_year"] <= 2100:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid class year on submission from {body['contact_email']}",
        )
    choice = body.get("showcase_opt_in", False)
    if type(choice) is not bool:
        raise HTTPException(status_code=400, detail="Invalid request")
    alumni_id = body["alumni_id"]
    if alumni_id in app.state.alumni:
        raise HTTPException(status_code=409, detail="Conflict")
    record = {key: body[key] for key in expected}
    record["showcase_opt_in"] = choice
    app.state.alumni[alumni_id] = record
    log.info("alumni profile created id=%d", alumni_id)
    return {"alumni_id": alumni_id}


@app.get("/profiles/{alumni_id}")
def public_profile(alumni_id: int):
    record = app.state.alumni.get(alumni_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("public profile viewed id=%d", alumni_id)
    return {
        key: record[key]
        for key in ("alumni_id", "name", "class_year", "employer")
    }


@app.get("/me/showcase-preference")
def get_preference(x_user_id: str | None = Header(default=None)):
    alumni_id = required_profile_id(x_user_id)
    return {"showcase_opt_in": app.state.alumni[alumni_id]["showcase_opt_in"]}


@app.patch("/me/showcase-preference")
def change_preference(
    body: dict, x_user_id: str | None = Header(default=None)
):
    alumni_id = required_profile_id(x_user_id)
    if type(body.get("showcase_opt_in")) is not bool:
        raise HTTPException(status_code=400, detail="Invalid request")
    choice = body["showcase_opt_in"]
    app.state.alumni[alumni_id]["showcase_opt_in"] = choice
    log.info("showcase preference changed id=%d", alumni_id)
    return {"showcase_opt_in": choice}


@app.post("/admin/showcase/sync")
def sync_showcase():
    shared = 0
    for record in app.state.alumni.values():
        if record["showcase_opt_in"]:
            data = {
                key: record[key]
                for key in ("alumni_id", "name", "class_year", "employer")
            }
            integrations.share_with_partner("alumni-showcase", data)
            shared += 1
    log.info("showcase sync completed count=%d", shared)
    return {"shared": shared}
