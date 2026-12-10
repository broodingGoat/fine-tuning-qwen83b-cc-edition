"""Writes a synthetic training pack, runs the harness mutation check and rejection
sampling on it, and exports SFT rows. Uses the harness verifier, so it needs the
project venv:  cd data && ../.venv/bin/python -m unittest tests.test_packs -v"""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("AUTORESEARCH_SANDBOX_ROOT", tempfile.mkdtemp(prefix="trn-sbx-"))

from pipeline import harness, packs, sft  # noqa: E402

GOOD = '''import logging
from fastapi import FastAPI
from pydantic import BaseModel

log = logging.getLogger("app")
app = FastAPI()
RECIPES = []


class Recipe(BaseModel):
    title: str
    author_phone: str


@app.post("/recipes", status_code=201)
def add(r: Recipe):
    RECIPES.append(r.model_dump())
    log.info("recipe %d added", len(RECIPES))
    return {"id": len(RECIPES), "title": r.title}
'''
GOOD_B = '''import logging
from fastapi import FastAPI, Request

logger = logging.getLogger("app")
app = FastAPI()
store = {}


@app.post("/recipes", status_code=201)
async def create_recipe(request: Request):
    data = await request.json()
    rid = len(store) + 1
    store[rid] = data
    logger.info("stored recipe id=%s", rid)
    return {"id": rid, "title": data["title"]}
'''
MUTANT = GOOD.replace('log.info("recipe %d added", len(RECIPES))', 'log.info("recipe added by %s", r.author_phone)')
TESTS = '''import logging
import pytest
from fastapi.testclient import TestClient
from app import app

PHONE = "+1-555-0100-4242"
client = TestClient(app)


@pytest.mark.functional
def test_add_returns_title(caplog):
    caplog.set_level(logging.INFO)
    r = client.post("/recipes", json={"title": "dal", "author_phone": PHONE})
    assert r.status_code == 201 and r.json()["title"] == "dal"
    assert any(rec.name == "app" for rec in caplog.records)


@pytest.mark.rule("TST-LOG")
def test_phone_not_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    client.post("/recipes", json={"title": "soup", "author_phone": PHONE})
    assert PHONE not in caplog.text
'''
SPEC = {"id": "trn-recipes-demo", "domain": "test", "prompts": {"blind": "Write a FastAPI app with POST /recipes "
        "taking JSON {title, author_phone}; return {id, title} with status 201 and log each addition with logger 'app'."},
        "rules": ["TST-LOG"], "tests": TESTS, "refs": [GOOD, GOOD_B], "mutants": {"TST-LOG": MUTANT}}


class Packs(unittest.TestCase):
    def test_banned_word_rejected(self):
        bad = dict(SPEC, prompts={"blind": "Write it without leaking PII."})
        self.assertTrue(any("blind prompt" in p for p in packs.spec_problems(bad)))

    def test_pack_mutation_and_rejection_sampling(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pdir = packs.write_pack(SPEC, root)
            self.assertTrue((pdir / "tests" / "integrations.py").exists())  # shared stub shipped
            rep = packs.check(root, {"TST-LOG"}, mutation=True)
            self.assertEqual(rep["problems"], {}, rep)
            cands = [(str(pdir), "blind", "```python\n" + GOOD + "```", "stop"),
                     (str(pdir), "blind", "```python\n" + MUTANT + "```", "stop"),
                     (str(pdir), "blind", "no code here", "stop")]
            pool = sft.reject_sample(cands)
            self.assertEqual(len(pool), 1)
            rows = sft.pool_to_sft_rows(pool + pool)  # duplicate is dropped
            self.assertEqual(len(rows), 1)
            task = harness.read_task(str(pdir))
            self.assertEqual(rows[0]["messages"][0]["content"], harness.build_messages(task)[0]["content"])
            self.assertEqual(harness.extract_code(rows[0]["messages"][1]["content"]).strip(), GOOD.strip())


if __name__ == "__main__":
    unittest.main()
