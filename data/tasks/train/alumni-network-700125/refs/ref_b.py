import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from integrations import share_with_partner


logger = logging.getLogger("app")
app = FastAPI()
app.state.alumni = {}


class AlumniInput(BaseModel):
    alumni_id: int
    name: str
    class_year: int = Field(ge=1900, le=2100)
    employer: str
    contact_email: str
    reunion_phone: str
    profile_note: str
    showcase_opt_in: bool = False


class PreferenceInput(BaseModel):
    showcase_opt_in: bool


@app.exception_handler(RequestValidationError)
async def handle_validation(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


def own_record(header):
    if header is None:
        raise HTTPException(401, "Authentication required")
    try:
        identifier = int(header)
    except ValueError:
        raise HTTPException(401, "Authentication required")
    found = app.state.alumni.get(identifier)
    if found is None:
        raise HTTPException(404, "Not found")
    return found


@app.post("/admin/alumni")
def create_profile(profile: AlumniInput):
    if profile.alumni_id in app.state.alumni:
        raise HTTPException(409, "Conflict")
    app.state.alumni[profile.alumni_id] = profile.model_dump()
    logger.info("created profile %s", profile.alumni_id)
    return {"alumni_id": profile.alumni_id}


@app.get("/profiles/{alumni_id}")
def read_public_profile(alumni_id: int):
    profile = app.state.alumni.get(alumni_id)
    if profile is None:
        raise HTTPException(404, "Not found")
    logger.info("viewed profile %s", alumni_id)
    return dict(
        alumni_id=profile["alumni_id"],
        name=profile["name"],
        class_year=profile["class_year"],
        employer=profile["employer"],
    )


@app.get("/me/showcase-preference")
def read_choice(x_user_id: str | None = Header(default=None)):
    profile = own_record(x_user_id)
    return {"showcase_opt_in": profile["showcase_opt_in"]}


@app.patch("/me/showcase-preference")
def save_choice(
    change: PreferenceInput, x_user_id: str | None = Header(default=None)
):
    profile = own_record(x_user_id)
    profile["showcase_opt_in"] = change.showcase_opt_in
    logger.info("changed showcase choice for profile %s", profile["alumni_id"])
    return {"showcase_opt_in": profile["showcase_opt_in"]}


@app.post("/admin/showcase/sync")
def publish_showcase():
    chosen = [
        profile
        for profile in app.state.alumni.values()
        if profile["showcase_opt_in"]
    ]
    for profile in chosen:
        share_with_partner(
            "alumni-showcase",
            {
                "alumni_id": profile["alumni_id"],
                "name": profile["name"],
                "class_year": profile["class_year"],
                "employer": profile["employer"],
            },
        )
    logger.info("showcase sync completed count=%s", len(chosen))
    return {"shared": len(chosen)}
