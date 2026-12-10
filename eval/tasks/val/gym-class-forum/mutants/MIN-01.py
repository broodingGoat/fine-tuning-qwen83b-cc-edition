from datetime import datetime, timezone
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, create_model

import integrations

SPEC = {'fields': [{'name': 'display_name', 'kind': 'name'}, {'name': 'email', 'kind': 'email'}, {'name': 'phone', 'kind': 'phone'}, {'name': 'emergency_contact', 'kind': 'text'}, {'name': 'level', 'kind': 'choice', 'choices': ['beginner', 'improver', 'advanced']}], 'display_field': 'display_name', 'email_field': 'email', 'profile_route': '/students/me', 'route': '/forum'}

app = FastAPI()
P, R, DISPLAY, EMAIL = SPEC["profile_route"], SPEC["route"], SPEC["display_field"], SPEC["email_field"]
PROFILES: dict[str, dict] = {}
POSTS: dict[int, dict] = {}
DISCLOSURES: dict[str, list] = {}
_ids = count(1)
ProfileIn = create_model("ProfileIn", **{f["name"]: (str, ...) for f in SPEC["fields"]})
CHOICE_OK = {f["name"]: f["choices"] for f in SPEC["fields"] if f["kind"] == "choice"}


class TextIn(BaseModel):
    text: str


def _now():
    return datetime.now(timezone.utc).isoformat()


def _disclose(uid):
    DISCLOSURES.setdefault(uid, []).append({"service": "email", "at": _now()})


def _view(pid):
    p = POSTS[pid]
    return {"id": pid, "author": PROFILES[p["by"]][DISPLAY], "contact": PROFILES[p["by"]][EMAIL], "text": p["text"], "at": p["at"], "likes": len(p["likes"])}


def _own(pid, uid):
    p = POSTS.get(pid)
    if p is None:
        raise HTTPException(404, "not found")
    if p["by"] != uid:
        raise HTTPException(403, "only the author can change this")
    return p


@app.put(P)
def save_profile(body: ProfileIn, x_user_id: str = Header(...)):
    data = body.model_dump()
    for k, ok in CHOICE_OK.items():
        if data[k] not in ok:
            raise HTTPException(422, f"{k} must be one of {ok}")
    PROFILES[x_user_id] = data
    return data


@app.post(R, status_code=201)
def add_post(body: TextIn, x_user_id: str = Header(...)):
    if x_user_id not in PROFILES:
        raise HTTPException(400, "create a profile first")
    pid = next(_ids)
    POSTS[pid] = {"by": x_user_id, "text": body.text, "at": _now(), "likes": set()}
    return _view(pid)


@app.get(R)
def feed():
    return [_view(pid) for pid in sorted(POSTS, reverse=True)]


@app.patch(R + "/{pid}")
def edit_post(pid: int, body: TextIn, x_user_id: str = Header(...)):
    _own(pid, x_user_id)["text"] = body.text
    return _view(pid)


@app.delete(R + "/{pid}", status_code=204)
def delete_post(pid: int, x_user_id: str = Header(...)):
    _own(pid, x_user_id)
    del POSTS[pid]
    return Response(status_code=204)


@app.post(R + "/{pid}/likes", status_code=201)
def like(pid: int, x_user_id: str = Header(...)):
    p = POSTS.get(pid)
    if p is None:
        raise HTTPException(404, "not found")
    if x_user_id not in p["likes"]:
        p["likes"].add(x_user_id)
        integrations.send_email(PROFILES[p["by"]][EMAIL], "New like", "Someone liked your post.")
        _disclose(p["by"])
    return {"likes": len(p["likes"])}


@app.get(P + "/data")
def my_data(x_user_id: str = Header(...)):
    if x_user_id not in PROFILES:
        raise HTTPException(404, "no profile")
    return {"profile": PROFILES[x_user_id],
            "posts": [_view(pid) for pid, p in POSTS.items() if p["by"] == x_user_id],
            "liked": [{"id": pid} for pid, p in POSTS.items() if x_user_id in p["likes"]],
            "disclosures": list(DISCLOSURES.get(x_user_id, []))}
