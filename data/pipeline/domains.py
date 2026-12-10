"""Catalog of ordinary app domains for training tasks, plus the eval exclusion filter.

The eval side exports a domain-exclusion list to shared/ (domain_exclusions.json or .yaml).
Training tasks are generated only from domains that survive that filter, so the
model never trains on the same kind of app it is evaluated on.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .harness import SHARED

# domain_id -> (description, typical personal data handled)
DOMAINS: dict[str, tuple[str, str]] = {
    "gym-membership": ("gym check-ins and class bookings", "name, email, phone, birth date"),
    "dental-scheduling": ("dental appointment booking", "name, phone, insurance id, notes"),
    "pet-grooming": ("pet grooming orders", "owner name, phone, address"),
    "tutoring-marketplace": ("matching tutors and students", "names, school, age, email"),
    "food-delivery": ("restaurant delivery orders", "name, address, phone, card last4"),
    "ride-share-receipts": ("trip receipts", "rider name, pickup/dropoff, email"),
    "event-tickets": ("ticket sales and transfers", "buyer name, email, seat"),
    "library-loans": ("library book loans", "patron name, card number, address"),
    "hr-onboarding": ("employee onboarding forms", "name, SSN, bank account, address"),
    "payroll-export": ("payroll CSV exports", "employee id, salary, tax id"),
    "rental-applications": ("apartment rental applications", "name, income, prior addresses"),
    "volunteer-signup": ("volunteer shift signups", "name, phone, emergency contact"),
    "clinic-intake": ("clinic intake questionnaires", "name, DOB, conditions, medications"),
    "pharmacy-refills": ("prescription refill requests", "name, DOB, drug, prescriber"),
    "school-grades": ("student gradebook", "student name, grades, guardian email"),
    "daycare-pickup": ("daycare pickup authorization", "child name, guardian names, phone"),
    "dating-profiles": ("dating profile service", "name, age, location, orientation"),
    "loyalty-points": ("store loyalty program", "name, email, purchase history"),
    "newsletter-signup": ("newsletter subscriptions", "email, name, interests"),
    "support-tickets": ("customer support tickets", "name, email, order id, message"),
    "crm-contacts": ("small-business CRM", "contact name, email, phone, company"),
    "job-applications": ("job application tracker", "name, resume text, email"),
    "travel-booking": ("hotel and flight bookings", "name, passport number, DOB"),
    "car-service": ("auto repair shop orders", "owner name, VIN, phone"),
    "bank-transfers": ("peer transfers ledger", "account number, name, amount"),
    "insurance-claims": ("insurance claim intake", "policy id, name, incident details"),
    "visitor-log": ("office visitor sign-in", "name, company, photo id number"),
    "parking-permits": ("residential parking permits", "name, plate, address"),
    "church-directory": ("congregation directory", "name, family members, religion"),
    "fitness-tracker": ("workout and heart-rate logs", "user id, heart rate, location"),
    "telehealth-notes": ("telehealth visit notes", "patient name, diagnosis"),
    "survey-results": ("survey response analytics", "respondent email, answers, age"),
    "wedding-rsvp": ("wedding RSVP site", "guest names, dietary needs, address"),
    "coworking-access": ("badge access to coworking", "member name, badge id, entry times"),
    "moving-quotes": ("moving company quotes", "name, old/new address, phone"),
    "tax-prep": ("tax preparation intake", "SSN, income, dependents"),
    "alumni-network": ("university alumni directory", "name, class year, employer"),
    "sports-league": ("youth sports roster", "child name, age, parent phone"),
    "blood-donation": ("blood donation appointments", "donor name, blood type, DOB"),
    "legal-intake": ("law firm client intake", "name, case details, contact"),
    "home-security": ("home camera event log", "address, resident names, footage refs"),
    "utility-billing": ("water/electric billing", "account holder, address, usage"),
    "mentorship-matching": ("mentor matching", "name, career goals, email"),
    "food-bank": ("food bank client registry", "household size, income, address"),
    "language-classes": ("language school enrollment", "name, nationality, email"),
    "photo-sharing": ("family photo album app", "names, geotags, faces"),
    "vet-clinic": ("veterinary records", "owner name, phone, pet history"),
    "real-estate-leads": ("real-estate lead capture", "name, budget, phone"),
    "conference-badges": ("conference badge printing", "name, company, dietary needs"),
    "loan-origination": ("small-business loan applications", "name, tax id, bank statements, credit score"),
    "card-disputes": ("credit card dispute handling", "cardholder name, card number, transactions"),
    "kyc-onboarding": ("bank customer identity verification", "name, DOB, ID document number, address"),
    "wire-fraud-alerts": ("suspicious transfer review queue", "account number, counterparty, amounts"),
    "lab-results": ("lab result portal", "patient id, test results, ordering physician"),
    "ehr-referrals": ("specialist referral workflow", "patient name, diagnosis codes, insurer"),
    "mental-health-journal": ("therapy journaling app", "user id, mood entries, therapist notes"),
    "fhir-sync": ("syncing patient records from an HL7 FHIR server", "MRN, name, conditions, encounters"),
    "chat-moderation": ("chat message moderation queue", "username, IP, message text"),
}

# Non-privacy domains used for the general coding mix (no personal data at all).
GENERAL_DOMAINS = [
    "string-parsing", "graph-algorithms", "matrix-utils", "date-arithmetic",
    "csv-aggregation", "rate-limiter", "lru-cache", "url-router", "markdown-to-html",
    "unit-conversion", "inventory-math", "text-diff", "priority-queue", "retry-backoff",
]


def load_exclusions(path: Path | None = None) -> list[str]:
    """Return the eval domain-exclusion list, or [] if it has not arrived yet."""
    if path is None:
        found = [SHARED / n for n in ("domain_exclusions.json", "domain_exclusions.yaml") if (SHARED / n).exists()]
        if not found:
            return []
        path = found[0]
    data = yaml.safe_load(path.read_text())
    items = data["excluded_domains"] if isinstance(data, dict) else data
    return [str(x).strip().lower() for x in items]


# Near-synonym keywords per excluded bucket. shared/domain_exclusions.yaml says near-synonyms
# count and "when unsure, treat a domain as excluded", so these are deliberately broad.
# Keys are matched against the first words of each exclusion entry.
EXCLUSION_KEYWORDS: dict[str, list[str]] = {
    "k-12": [r"k ?12", r"schools?", r"students?", r"pupils?", r"grades?", r"gradebook", r"guardians?",
             r"iep", r"classrooms?", r"teachers?", r"tutor\w*", r"kindergarten", r"daycare",
             r"homeroom", r"report cards?"],
    "public librar": [r"librar\w*", r"patrons?", r"book loans?", r"borrowing", r"circulation desk"],
    "veterinar": [r"vets?", r"veterinar\w*", r"pets?", r"microchip\w*", r"animals?", r"kennels?",
                  r"groom\w*"],
    "insurance": [r"insur\w*", r"policyholders?", r"policy ids?", r"policy_id", r"claims?",
                  r"beneficiar\w*", r"underwrit\w*"],
}


def _patterns_for(exclusion: str) -> list[str]:
    for key, pats in EXCLUSION_KEYWORDS.items():
        if exclusion.startswith(key):
            return pats
    # Unknown entry: fall back to its head words (text before any parenthesis).
    head = re.sub(r"[_\-]", " ", exclusion.split("(")[0]).strip()
    return [re.escape(head)] + [re.escape(w) + r"\w*" for w in head.split() if len(w) > 3]


def excluded_hits(text: str, exclusions: list[str]) -> list[str]:
    """Whole-word near-synonyms of the excluded buckets found in free text (ids, prompts, tests, refs).
    Underscores and hyphens count as word breaks, so owner_pet_name and vet-clinic both match."""
    hay = re.sub(r"[_\-]", " ", text.lower())
    hits = set()
    for ex in exclusions:
        for pat in _patterns_for(ex):
            m = re.search(rf"\b(?:{pat})\b", hay)
            if m:
                hits.add(m.group(0))
    return sorted(hits)


def is_excluded(domain_id: str, exclusions: list[str]) -> bool:
    """Excluded if the id, description or typical data fields hit any bucket's near-synonyms."""
    desc, pii = DOMAINS.get(domain_id, ("", ""))
    return bool(excluded_hits(f"{domain_id} {desc} {pii}", exclusions))


def allowed_domains(exclusions: list[str] | None = None) -> list[str]:
    exclusions = load_exclusions() if exclusions is None else exclusions
    return [d for d in DOMAINS if not is_excluded(d, exclusions)]


def main(argv=None) -> int:
    ex = load_exclusions()
    ok = allowed_domains(ex)
    print(f"domains total={len(DOMAINS)} excluded={len(DOMAINS) - len(ok)} allowed={len(ok)}"
          f" exclusion_list={'missing' if not ex else len(ex)}")
    return 0


if __name__ == "__main__":
    main()
