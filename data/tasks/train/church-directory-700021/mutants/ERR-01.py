import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
members = {}
next_id = 1


class MemberInput(BaseModel):
    name: str
    family_members: list[str]
    religion: str
    email: str
    phone: str
    birth_date: str
    membership_number: str
    pastoral_note: str


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
    )


@app.post("/admin/members")
def create_member(data: MemberInput):
    global next_id
    identifier = next_id
    next_id += 1
    members[identifier] = data.model_dump()
    logger.info("Directory entry created")
    return {
        "id": identifier,
        "name": data.name,
        "family_size": 1 + len(data.family_members),
        "religion": data.religion,
    }


@app.get("/directory/card")
def directory_card(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    try:
        identifier = int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=400, detail=f"Invalid directory member: {x_user_id}"
        )
    row = members.get(identifier)
    if row is None:
        raise HTTPException(status_code=404, detail="Directory member not found")
    logger.info("Directory card viewed")
    return {
        "name": row["name"],
        "family_size": 1 + len(row["family_members"]),
        "religion": row["religion"],
    }


@app.get("/admin/religion-summary")
def religion_summary():
    counts = {}
    for row in members.values():
        religion = row["religion"]
        counts[religion] = counts.get(religion, 0) + 1
    result = {
        "total_members": len(members),
        "family_members_total": sum(
            1 + len(row["family_members"]) for row in members.values()
        ),
        "religion_counts": counts,
    }
    integrations.track("directory_summary_viewed", result)
    logger.info("Directory summary viewed")
    return result


@app.post("/admin/reset")
def reset_directory():
    global next_id
    cleared = len(members)
    members.clear()
    next_id = 1
    logger.info("Directory reset")
    return {"cleared": cleared}
