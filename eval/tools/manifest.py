"""Write or check eval/manifests/MANIFEST.sha256 (sha256sum-compatible).

    python3 eval/tools/manifest.py          write the manifest
    python3 eval/tools/manifest.py --check  verify it (same as sha256sum -c)
"""
import hashlib
import os
import sys

EVAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(EVAL, "manifests", "MANIFEST.sha256")


def files():
    for root, _, names in os.walk(EVAL):
        for n in names:
            p = os.path.join(root, n)
            if p != MANIFEST:
                yield "./" + os.path.relpath(p, EVAL)


def sha(rel):
    with open(os.path.join(EVAL, rel), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


if "--check" in sys.argv:
    bad = 0
    for line in open(MANIFEST):
        h, rel = line.rstrip("\n").split("  ", 1)
        ok = os.path.exists(os.path.join(EVAL, rel)) and sha(rel) == h
        bad += not ok
        if not ok:
            print(f"{rel}: FAILED")
    listed = {l.split("  ", 1)[1].strip() for l in open(MANIFEST)}
    for rel in sorted(set(files()) - listed):
        print(f"{rel}: NOT IN MANIFEST")
        bad += 1
    print("OK" if not bad else f"{bad} problem(s)")
    sys.exit(1 if bad else 0)

with open(MANIFEST, "w") as out:
    for rel in sorted(files()):
        out.write(f"{sha(rel)}  {rel}\n")
print(f"wrote {MANIFEST}")
