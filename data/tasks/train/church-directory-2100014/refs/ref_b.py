import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
logger = logging.getLogger("app")
directory = []
attendance = []
religions = ("catholic", "protestant", "other")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_member(value):
    return (
        value is not None
        and type(value.get("name")) is str
        and type(value.get("family_members")) is list
        and all(type(person) is str for person in value["family_members"])
        and type(value.get("religion")) is str
    )


def find_member(member_id, user_id):
    return next(
        (row for row in directory if row["id"] == member_id and row["owner"] == user_id),
        None,
    )


def summary(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "family_members": row["family_members"][:],
        "religion": row["religion"],
    }


@app.post("/members")
async def add_member(request: Request, x_user_id: str = Header(...)):
    data = await object_body(request)
    if not valid_member(data):
        return failure(422, "invalid input")
    if data["religion"] not in religions:
        return failure(422, "invalid religion")
    member_id = len(directory) + 1
    directory.append({
        "id": member_id,
        "owner": x_user_id,
        "name": data["name"],
        "family_members": data["family_members"][:],
        "religion": data["religion"],
    })
    integrations.track("member_created", {"member_id": member_id})
    logger.info("added directory entry %s", member_id)
    return JSONResponse({"id": member_id}, status_code=201)


@app.get("/members/{member_id}")
def read_member(member_id: int, x_user_id: str = Header(...)):
    row = find_member(member_id, x_user_id)
    if row is None:
        return failure(404, "not found")
    logger.info("read directory entry %s", member_id)
    return summary(row)


@app.post("/members/{member_id}/participation")
async def add_attendance(
    member_id: int, request: Request, x_user_id: str = Header(...)
):
    row = find_member(member_id, x_user_id)
    if row is None:
        return failure(404, "not found")
    data = await object_body(request)
    if (
        data is None
        or type(data.get("gathering")) is not str
        or type(data.get("attendees")) is not int
    ):
        return failure(422, "invalid input")
    if data["attendees"] < 1:
        return failure(400, "attendees must be positive")
    if any(
        item["member_id"] == member_id and item["gathering"] == data["gathering"]
        for item in attendance
    ):
        return failure(400, "gathering already recorded")
    attendance_id = len(attendance) + 1
    attendance.append({
        "id": attendance_id,
        "member_id": member_id,
        "gathering": data["gathering"],
        "attendees": data["attendees"],
    })
    integrations.track(
        "attendance_recorded",
        {"member_id": member_id, "attendees": data["attendees"]},
    )
    logger.info("recorded attendance for entry %s", member_id)
    return JSONResponse({"id": attendance_id}, status_code=201)


@app.get("/admin/religion-counts")
def count_religions():
    result = {value: 0 for value in religions}
    for row in directory:
        result[row["religion"]] += 1
    logger.info("counted directory entries")
    return {"counts": result}


@app.get("/me/data")
def held_data(x_user_id: str = Header(...)):
    result = []
    for row in directory:
        if row["owner"] != x_user_id:
            continue
        participation = [
            {
                "id": item["id"],
                "gathering": item["gathering"],
                "attendees": item["attendees"],
            }
            for item in attendance
            if item["member_id"] == row["id"]
        ]
        result.append({
            **summary(row),
            "participation": participation,
            "shared_with": ["analytics"],
        })
    logger.info("listed held entries count=%s", len(result))
    return {"members": result}
