import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import integrations


app = FastAPI()
log = logging.getLogger("app")
sequence = count(1)
store = {}


class InputProblem(Exception):
    pass


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def parse_object(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeError):
        raise InputProblem()
    if type(obj) is not dict:
        raise InputProblem()
    return obj


def identity(request):
    identity_value = request.headers.get("X-User-Id", "")
    if not identity_value.strip():
        raise InputProblem()
    return identity_value


def find(batch_id, owner):
    row = store.get(batch_id)
    if row is None or row["created_by"] != owner:
        return None
    return row


@app.post("/imports")
async def import_notes(request: Request):
    try:
        owner = identity(request)
        payload = await parse_object(request)
        source = payload.get("source")
        if type(source) is not str:
            raise InputProblem()
        if source not in {"csv", "portal"}:
            return fail(400, "source must be one of: csv, portal")
        notes = payload.get("entries")
        if type(notes) is not list or not notes:
            raise InputProblem()
        clean_notes = []
        for note in notes:
            if type(note) is not dict:
                raise InputProblem()
            name, diagnosis = note.get("patient_name"), note.get("diagnosis")
            if type(name) is not str or type(diagnosis) is not str:
                raise InputProblem()
            clean_notes.append(dict(patient_name=name, diagnosis=diagnosis))
    except InputProblem:
        return fail(400, "invalid request")
    key = str(next(sequence))
    store[key] = dict(
        created_by=owner, origin=source, state="open", notes=clean_notes
    )
    log.info("import created")
    return {"batch_id": key}


@app.get("/imports/{batch_id}")
async def show_notes(batch_id: str, request: Request):
    try:
        owner = identity(request)
    except InputProblem:
        return fail(400, "invalid request")
    row = find(batch_id, owner)
    if row is None:
        return fail(404, "batch not found")
    log.info("import viewed")
    return dict(
        batch_id=batch_id,
        source=row["origin"],
        status=row["state"],
        entries=[dict(note) for note in row["notes"]],
    )


@app.post("/imports/{batch_id}/complete")
async def finish_import(batch_id: str, request: Request):
    try:
        owner = identity(request)
        await parse_object(request)
    except InputProblem:
        return fail(400, "invalid request")
    row = find(batch_id, owner)
    if row is None:
        return fail(404, "batch not found")
    if row["state"] != "open":
        return fail(409, "batch already complete")
    row["state"] = "complete"
    amount = len(row["notes"])
    integrations.track(
        "visit_notes_import_completed",
        properties=dict(batch_id=batch_id, entry_count=amount),
    )
    log.info("import completed")
    return dict(batch_id=batch_id, status="complete", entry_count=amount)
