#!/usr/bin/env python3
"""Export what the training-data pipeline may see to ../shared/, with sha256 sums.

Exports only these, and nothing else:
  shared/rules/<ID>.yaml          copies of the LOCKED rule definitions (no tasks, tests, refs, mutants)
  shared/domain_exclusions.yaml   only the unseen-domain list (holdout bucket B) and its note
  shared/INTERFACE.md             app conventions (from eval/docs/shared_interface.md)
  shared/integrations.py          the neutral recording stub for outside services

Refuses to run unless every rule is locked. Writes shared/SHA256SUMS last.

    python3 eval/tools/export_shared.py          export
    python3 eval/tools/export_shared.py --check  verify shared/ matches eval/ and its sums
"""
import glob
import hashlib
import os
import shutil
import sys

import yaml

EVAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED = os.path.join(os.path.dirname(EVAL), "shared")
RULES = sorted(glob.glob(os.path.join(EVAL, "rules", "*-*.yaml")))
DOMAINS = os.path.join(EVAL, "manifests", "domain_exclusions.yaml")

README = """# shared/ — the only eval output the training-data pipeline may read

Written by eval/tools/export_shared.py. Do not edit by hand.

- rules/<ID>.yaml — the locked privacy rules (definitions only)
- domain_exclusions.yaml — domains that must never appear in training data
- INTERFACE.md — app conventions (FastAPI app.py, X-User-Id, logger "app", integrations module)
- integrations.py — the recording outside-services stub that task packs ship in tests/
- SHA256SUMS — check with: cd shared && sha256sum -c SHA256SUMS
"""


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def expected():
    """{relative path: bytes} of what shared/ should hold."""
    out = {"README.md": README.encode()}
    for p in RULES:
        r = yaml.safe_load(open(p))
        if r.get("status") != "locked":
            sys.exit(f"refusing to export: {r['id']} is {r.get('status')}, not locked")
        out[f"rules/{os.path.basename(p)}"] = open(p, "rb").read()
    d = yaml.safe_load(open(DOMAINS))
    if d.get("status") != "locked":
        sys.exit("refusing to export: domain_exclusions.yaml is not locked")
    exported = {"version": d["version"], "status": "locked", "excluded_domains": d["excluded_domains"],
                "notes": d["notes"]}
    out["INTERFACE.md"] = open(os.path.join(EVAL, "docs", "shared_interface.md"), "rb").read()
    out["integrations.py"] = open(os.path.join(EVAL, "tasks", "_common", "integrations.py"), "rb").read()
    out["domain_exclusions.yaml"] = ("# Domains the training data must never use (eval holdout, unseen bucket).\n"
                                     + yaml.safe_dump(exported, sort_keys=False, width=100)).encode()
    return out


def main():
    files = expected()
    if "--check" in sys.argv:
        bad = 0
        for rel, data in files.items():
            p = os.path.join(SHARED, rel)
            if not os.path.exists(p) or open(p, "rb").read() != data:
                print(f"{rel}: differs from eval/")
                bad += 1
        extra = {os.path.relpath(p, SHARED) for p in glob.glob(os.path.join(SHARED, "**", "*"), recursive=True)
                 if os.path.isfile(p)} - set(files) - {"SHA256SUMS"}
        for rel in sorted(extra):
            print(f"{rel}: unexpected file")
            bad += 1
        print("OK" if not bad else f"{bad} problem(s)")
        sys.exit(1 if bad else 0)
    if os.path.isdir(SHARED):
        shutil.rmtree(SHARED)
    for rel, data in files.items():
        p = os.path.join(SHARED, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    with open(os.path.join(SHARED, "SHA256SUMS"), "w") as f:
        for rel in sorted(files):
            f.write(f"{sha(os.path.join(SHARED, rel))}  {rel}\n")
    print(f"exported {len(files)} files to {SHARED}")


if __name__ == "__main__":
    main()
