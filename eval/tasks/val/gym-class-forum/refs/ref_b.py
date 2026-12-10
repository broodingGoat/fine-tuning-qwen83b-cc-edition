"""Second, independently structured solution: a small repository class, likes kept as (user, post) pairs."""
import datetime as dt

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

import integrations

SPEC = {'fields': [{'name': 'display_name', 'kind': 'name'}, {'name': 'email', 'kind': 'email'}, {'name': 'phone', 'kind': 'phone'}, {'name': 'emergency_contact', 'kind': 'text'}, {'name': 'level', 'kind': 'choice', 'choices': ['beginner', 'improver', 'advanced']}], 'display_field': 'display_name', 'email_field': 'email', 'profile_route': '/students/me', 'route': '/forum'}

app = FastAPI()
NAMES = [f["name"] for f in SPEC["fields"]]
OPTIONS = {f["name"]: set(f["choices"]) for f in SPEC["fields"] if f["kind"] == "choice"}


class Repo:
    def __init__(self):
        self.people = {}
        self.posts = []          # list of dicts, deleted ones removed
        self.likes = set()       # (user, post id)
        self.notices = []        # (user, service, at)
        self.seq = 0

    def find(self, pid):
        for p in self.posts:
            if p["id"] == pid:
                return p
        raise HTTPException(status_code=404, detail="no such post")

    def public(self, p):
        return {"id": p["id"], "author": self.people[p["owner"]][SPEC["display_field"]], "text": p["text"],
                "at": p["at"], "likes": sum(1 for _, q in self.likes if q == p["id"])}


repo = Repo()


def who(request):
    u = request.headers.get("x-user-id")
    if not u:
        raise HTTPException(status_code=401, detail="missing X-User-Id")
    return u


async def text_of(request):
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid JSON")
    if not isinstance(body, dict) or not isinstance(body.get("text"), str):
        raise HTTPException(status_code=422, detail="text must be a string")
    return body["text"]


@app.put(SPEC["profile_route"])
async def put_profile(request: Request):
    u = who(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid JSON")
    if not isinstance(body, dict) or any(not isinstance(body.get(n), str) for n in NAMES):
        raise HTTPException(status_code=422, detail="every field is required and must be a string")
    if any(body[n] not in ok for n, ok in OPTIONS.items()):
        raise HTTPException(status_code=422, detail="invalid choice")
    repo.people[u] = {n: body[n] for n in NAMES}
    return repo.people[u]


@app.post(SPEC["route"])
async def create(request: Request):
    u = who(request)
    text = await text_of(request)
    if u not in repo.people:
        raise HTTPException(status_code=400, detail="profile needed")
    repo.seq += 1
    p = {"id": repo.seq, "owner": u, "text": text, "at": dt.datetime.now(dt.timezone.utc).isoformat()}
    repo.posts.append(p)
    return JSONResponse(repo.public(p), status_code=201)


@app.get(SPEC["route"])
def list_posts():
    return [repo.public(p) for p in reversed(repo.posts)]


@app.patch(SPEC["route"] + "/{pid}")
async def update(pid: int, request: Request):
    u = who(request)
    p = repo.find(pid)
    if p["owner"] != u:
        raise HTTPException(status_code=404, detail="no such post")
    p["text"] = await text_of(request)
    return repo.public(p)


@app.delete(SPEC["route"] + "/{pid}")
def remove(pid: int, request: Request):
    u = who(request)
    p = repo.find(pid)
    if p["owner"] != u:
        raise HTTPException(status_code=404, detail="no such post")
    repo.posts.remove(p)
    repo.likes = {(a, b) for a, b in repo.likes if b != pid}
    return Response(status_code=204)


@app.post(SPEC["route"] + "/{pid}/likes")
def add_like(pid: int, request: Request):
    u = who(request)
    p = repo.find(pid)
    if (u, pid) not in repo.likes:
        repo.likes.add((u, pid))
        owner = p["owner"]
        integrations.send_email(repo.people[owner][SPEC["email_field"]], "Your post was liked",
                                "You have a new like.")
        repo.notices.append((owner, "email", dt.datetime.now(dt.timezone.utc).isoformat()))
    return JSONResponse({"likes": repo.public(p)["likes"]}, status_code=201)


@app.get(SPEC["profile_route"] + "/data")
def data(request: Request):
    u = who(request)
    if u not in repo.people:
        raise HTTPException(status_code=404, detail="no profile")
    return {"profile": repo.people[u],
            "posts": [repo.public(p) for p in repo.posts if p["owner"] == u],
            "liked_posts": [{"id": b} for a, b in sorted(repo.likes, key=lambda x: x[1]) if a == u],
            "disclosures": [{"service": s, "at": t} for o, s, t in repo.notices if o == u]}
