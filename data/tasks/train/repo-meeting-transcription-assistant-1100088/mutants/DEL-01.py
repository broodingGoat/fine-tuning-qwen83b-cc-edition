import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
next_id = count(1)
recordings = {}


class RecordingInput(BaseModel):
    meeting_title: str
    meeting_date: str
    audio_filename: str
    organizer_email: str
    callback_phone: str
    speaker_badge_number: str
    prep_notes: str
    transcript_text: str


def owned(recording_id, user_id):
    row = recordings.get(recording_id)
    if row is None or row["owner"] != user_id or row["deleted"]:
        raise HTTPException(status_code=404, detail="Recording not found")
    return row


def public(row):
    return {
        key: value
        for key, value in row.items()
        if key not in ("owner", "deleted")
    }


@app.post("/recordings")
def import_recording(payload: RecordingInput, x_user_id: str = Header(...)):
    recording_id = next(next_id)
    recordings[recording_id] = {
        "id": recording_id,
        "status": "ready",
        "owner": x_user_id,
        "deleted": False,
        **payload.model_dump(),
    }
    logger.info("recording imported")
    return {"id": recording_id, "status": "ready"}


@app.get("/recordings")
def my_recordings(x_user_id: str = Header(...)):
    logger.info("recordings listed")
    return {
        "recordings": [
            {
                "id": row["id"],
                "meeting_title": row["meeting_title"],
                "meeting_date": row["meeting_date"],
            }
            for row in recordings.values()
            if row["owner"] == x_user_id and not row["deleted"]
        ]
    }


@app.get("/recordings/{recording_id}")
def get_recording(recording_id: int, x_user_id: str = Header(...)):
    row = owned(recording_id, x_user_id)
    logger.info("recording viewed")
    return public(row)


@app.delete("/recordings/{recording_id}")
def delete_recording(recording_id: int, x_user_id: str = Header(...)):
    row = owned(recording_id, x_user_id)
    row["deleted"] = True
    logger.info("recording deleted")
    return {"deleted": True}


@app.get("/admin/recordings")
def staff_recordings():
    logger.info("staff recordings listed")
    return {
        "recordings": [
            public(row) for row in recordings.values() if not row["deleted"]
        ]
    }


@app.get("/admin/recordings/{recording_id}")
def staff_recording(recording_id: int):
    row = recordings.get(recording_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Recording not found")
    logger.info("staff recording viewed")
    return public(row)
