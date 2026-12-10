"""Scan cloned permissive repos for privacy patterns and security fixes (read-only; nothing is run).

  ../.venv/bin/python -m pipeline.repo_scan            # repos in data/work/repos/<owner>__<name>

Outputs (data/work/seeds/):
  manifest.json              repo, commit, license, files scanned / kept, drops by reason
  candidates.jsonl           {repo, commit, path, language, patterns[], score, excerpt}  (excerpt is for
                             the idea writer only; it is never used as a training answer)
  security_commits.jsonl     {repo, commit, subject}  (commit subjects that describe fixes)
data/THIRD-PARTY-NOTICES.md  every repo's LICENSE and NOTICE text
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent
REPOS = DATA / "work" / "repos"
OUT = DATA / "work" / "seeds"
NOTICES = DATA / "THIRD-PARTY-NOTICES.md"

LICENSES = {  # checked via the GitHub API and each LICENSE file on 2026-12-10
    "CorentinTh/enclosed": "Apache-2.0", "cassiozen/notesd": "MIT", "stban1983/notesme": "MIT",
    "Mintplex-Labs/anything-llm": "MIT", "Zackriya-Solutions/meetily": "MIT", "usememos/memos": "MIT",
    "umami-software/umami": "MIT", "nearai/ironclaw": "Apache-2.0", "medplum/medplum": "Apache-2.0",
    "health-assistant-io/health-assistant": "Apache-2.0", "Nirmitee-tech/EHRConnect": "Apache-2.0",
    "OpenFin8/openfin8-us": "Apache-2.0", "OpenFin8/openfin8-core": "Apache-2.0",
    "opensource-finance/osprey": "Apache-2.0", "JiRaska/open-bank-oss": "Apache-2.0",
}
EXT = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "javascript", ".go": "go",
       ".rs": "rust", ".kt": "kotlin", ".sql": "sql"}
SKIP_DIRS = {"node_modules", "vendor", "third_party", ".git", "dist", "build", "public", "assets", "icons",
             "fonts", "locales", "i18n", "seeds", "terminology", "valuesets", "fixtures", "migrations",
             "__snapshots__", "generated", "examples", "docs"}
COPYLEFT = re.compile(r"\b(A?GPL|LGPL|MPL-|Mozilla Public|CC-BY-NC|SSPL)\b|All rights reserved", re.I)
CODESETS = re.compile(r"\b(SNOMED|ICD-?10|LOINC|CPT[- ]code|ISO ?20022)\b", re.I)
GENERATED = re.compile(r"auto-?generated|do not edit|@generated", re.I)

PATTERNS = {
    "encryption": r"crypto\.subtle|AES-?GCM|aes_gcm|pbkdf2|argon2|encrypt\(|envelope",
    "expiry_deletion": r"\bttl\b|expires?_?at|expir(e|y|ation)|self.?destruct|burn.?after|purge|hard.?delete|soft.?delete|retention",
    "consent": r"\bconsent|revok|opt.?(in|out)|withdraw",
    "access_control": r"\brbac\b|permission|authoriz|forbidden|tenant|workspace_?id|owner_?id|row.?level|scope",
    "audit": r"audit.?(log|event|trail)|AuditEvent",
    "redaction_logging": r"redact|scrub|mask(ed|ing)?\b|sanitiz|pii|phi\b",
    "analytics_minimal": r"cookieless|anonymi[sz]|hash(ed)?_?(ip|session|visitor)|do.?not.?track|telemetry",
    "data_export": r"data.?export|export.?(my|user).?data|subject.?access|right.?to",
}
PAT_RE = {k: re.compile(v, re.I) for k, v in PATTERNS.items()}
SECURITY_COMMIT = re.compile(r"\b(security|vuln|CVE-|leak|expos|unauthori[sz]ed|idor|privilege|bypass|"
                             r"xss|csrf|injection|sanitiz|redact|permission|access control|tenant isolation)\b", re.I)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=600).stdout


def scan_repo(name: str, path: Path, drops: Counter) -> tuple[list[dict], int]:
    commit = git(path, "rev-parse", "HEAD").strip()
    out, scanned = [], 0
    for f in path.rglob("*"):
        if not f.is_file() or f.suffix not in EXT:
            continue
        rel = f.relative_to(path)
        if any(p in SKIP_DIRS for p in rel.parts[:-1]):
            drops["excluded_dir"] += 1
            continue
        if re.search(r"(\.test|\.spec|_test)\.|\.d\.ts$|\.min\.js$|lock", f.name):
            drops["test_or_lock_or_typedef"] += 1
            continue
        scanned += 1
        try:
            text = f.read_text(errors="replace")
        except OSError:
            drops["unreadable"] += 1
            continue
        if len(text) < 300 or len(text) > 60_000:
            drops["too_small_or_large"] += 1
            continue
        head = "\n".join(text.splitlines()[:50])
        if COPYLEFT.search(head):
            drops["copyleft_or_reserved_header"] += 1
            continue
        if GENERATED.search(head):
            drops["generated"] += 1
            continue
        if CODESETS.search(text):
            drops["clinical_or_financial_codeset"] += 1
            continue
        hits = {k: len(r.findall(text)) for k, r in PAT_RE.items()}
        tags = [k for k, v in hits.items() if v]
        score = sum(min(v, 5) for v in hits.values())
        if score < 4:
            drops["no_privacy_pattern"] += 1
            continue
        out.append({"repo": name, "commit": commit, "path": str(rel), "language": EXT[f.suffix],
                    "license": LICENSES[name], "patterns": tags, "score": score, "chars": len(text),
                    "excerpt": text[:6000]})
    return out, scanned


def main(argv=None) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest, all_cands, sec, notices = [], [], [], ["# Third-party notices\n",
        "Task ideas in this dataset were inspired by the following open-source projects. No source code from "
        "them is included in training answers. Their license and notice files are reproduced below.\n"]
    for d in sorted(REPOS.iterdir()):
        name = d.name.replace("__", "/", 1)
        if name not in LICENSES:
            continue
        drops = Counter()
        cands, scanned = scan_repo(name, d, drops)
        cands.sort(key=lambda c: -c["score"])
        all_cands += cands
        for line in git(d, "log", "--format=%H%x09%s", "-n", "20000").splitlines():
            h, _, subj = line.partition("\t")
            if SECURITY_COMMIT.search(subj):
                sec.append({"repo": name, "commit": h, "subject": subj[:200]})
        commit = git(d, "rev-parse", "HEAD").strip()
        manifest.append({"repo": name, "url": f"https://github.com/{name}", "commit": commit,
                         "license": LICENSES[name], "files_scanned": scanned, "candidates": len(cands),
                         "security_commits": sum(1 for s in sec if s["repo"] == name), "drops": dict(drops)})
        notices.append(f"\n## {name} ({LICENSES[name]}) at commit {commit}\n")
        for fn in ("LICENSE", "LICENSE.md", "LICENSE.txt", "NOTICE", "NOTICE.md", "NOTICE.txt"):
            p = d / fn
            if p.exists():
                notices.append(f"\n### {fn}\n\n```\n{p.read_text(errors='replace').strip()}\n```\n")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (OUT / "candidates.jsonl").write_text("".join(json.dumps(c) + "\n" for c in all_cands))
    (OUT / "security_commits.jsonl").write_text("".join(json.dumps(s) + "\n" for s in sec))
    NOTICES.write_text("".join(notices))
    for m in manifest:
        print(f"{m['repo']:40s} {m['license']:11s} scanned={m['files_scanned']:5d} "
              f"candidates={m['candidates']:4d} sec_commits={m['security_commits']}")
    kept_copyleft = sum(1 for c in all_cands if COPYLEFT.search("\n".join(c["excerpt"].splitlines()[:50])))
    print("copyleft headers kept:", kept_copyleft, "| total candidates:", len(all_cands), "| security commits:", len(sec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
