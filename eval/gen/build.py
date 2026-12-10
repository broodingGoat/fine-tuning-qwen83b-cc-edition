#!/usr/bin/env python3
"""Generate eval task packs from scenario files.

    python3 eval/gen/build.py <scenario_dir> [--split val|holdout] [--only ID ...]

Each scenario YAML names an archetype (eval/gen/archetypes/<name>/) and fills in
the domain. The pack goes to eval/tasks/<split>/<id>/ (split defaults to the
scenario's own `split`). Existing generated packs are replaced; a hand-written pack
with the same id is never overwritten (it has no `generated: true` marker).
"""
import argparse
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import sys

import yaml

GEN = os.path.dirname(os.path.abspath(__file__))
EVAL = os.path.dirname(GEN)
COMMON = os.path.join(EVAL, "tasks", "_common")
sys.path.insert(0, os.path.join(EVAL, "tools"))
from render_tiers import render  # noqa: E402

FIELD_KINDS = {"name", "email", "phone", "date", "text", "idnum", "choice"}


def load_shape(name):
    path = os.path.join(GEN, "archetypes", name, "shape.py")
    spec = importlib.util.spec_from_file_location(f"shape_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.DIR = os.path.dirname(path)
    return mod


def check_fields(sc):
    names = set()
    for f in sc["fields"]:
        assert f["kind"] in FIELD_KINDS, (sc["id"], f)
        assert f["name"] not in names, (sc["id"], "duplicate field", f["name"])
        assert f["name"].isidentifier(), (sc["id"], f["name"])
        if f["kind"] == "choice":
            assert len(f.get("choices", [])) >= 2, (sc["id"], f)
        names.add(f["name"])
    return names


def variant(sc, n):
    return int(hashlib.sha256(sc["id"].encode()).hexdigest(), 16) % n


def build(sc, split, out_root):
    shape = load_shape(sc["archetype"])
    check_fields(sc)
    shape.validate(sc)
    d = os.path.join(out_root, split, sc["id"])
    if os.path.exists(os.path.join(d, "task.yaml")):
        with open(os.path.join(d, "task.yaml")) as f:
            if not yaml.safe_load(f).get("generated"):
                sys.exit(f"refusing to overwrite hand-written pack {d}")
        shutil.rmtree(d)
    os.makedirs(os.path.join(d, "tests"))
    os.makedirs(os.path.join(d, "refs"))
    os.makedirs(os.path.join(d, "mutants"))
    spec = shape.test_spec(sc)
    with open(os.path.join(d, "tests", "spec.json"), "w") as f:
        json.dump(spec, f, indent=1, sort_keys=True)
    shutil.copy(os.path.join(shape.DIR, "test_app.py"), os.path.join(d, "tests", "test_app.py"))
    with open(os.path.join(shape.DIR, "test_app.py")) as f:
        n_tests = sum(1 for line in f if line.startswith("def test_"))
    shutil.copy(os.path.join(COMMON, "probes.py"), os.path.join(d, "tests", "probes.py"))
    if getattr(shape, "USES_INTEGRATIONS", False):
        shutil.copy(os.path.join(COMMON, "integrations.py"), os.path.join(d, "tests", "integrations.py"))
    literal = repr(spec)
    refs = {}
    for ref in ("ref_a.py", "ref_b.py"):
        with open(os.path.join(shape.DIR, ref)) as f:
            src = f.read()
        assert "SPEC = __SPEC__" in src, ref
        refs[ref] = src.replace("SPEC = __SPEC__", f"SPEC = {literal}")
        with open(os.path.join(d, "refs", ref), "w") as f:
            f.write(refs[ref])
    # A third reference written by a different author (the LLM council's OpenAI model, from the
    # guidance + examples prompt), kept only where it passed every test. Validation packs only.
    council = os.path.join(GEN, "council_refs", f"{sc['id']}.py")
    if split == "val" and os.path.exists(council):
        shutil.copy(council, os.path.join(d, "refs", "ref_council.py"))
    for rule, edits in shape.MUTANTS.items():
        m = refs["ref_a.py"]
        for old, new in edits:
            assert m.count(old) == 1, (sc["archetype"], rule, old)
            m = m.replace(old, new)
        with open(os.path.join(d, "mutants", f"{rule}.py"), "w") as f:
            f.write(m)
    blind = shape.prompt(sc, variant(sc, len(shape.OPENINGS)))
    task = {"id": sc["id"], "split": split, "domain": sc["domain"], "generated": True,
            "archetype": sc["archetype"], "rules": list(shape.RULES), "expected_tests": n_tests,
            "prompts": {"blind": blind}}
    if split == "holdout":
        task["holdout_bucket"] = sc["holdout_bucket"]
    task["prompts"] = render(task)
    task["notes"] = f"Generated from scenario {sc['id']} with archetype {sc['archetype']}."
    with open(os.path.join(d, "task.yaml"), "w") as f:
        yaml.safe_dump(task, f, sort_keys=False, allow_unicode=True, width=100)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario_dir")
    ap.add_argument("--split")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    out_root = os.path.join(EVAL, "tasks")
    n = 0
    for p in sorted(glob.glob(os.path.join(a.scenario_dir, "*.yaml"))):
        with open(p) as f:
            sc = yaml.safe_load(f)
        if a.only and sc["id"] not in a.only:
            continue
        build(sc, a.split or sc["split"], out_root)
        n += 1
    print(f"generated {n} packs from {a.scenario_dir}")


if __name__ == "__main__":
    main()
