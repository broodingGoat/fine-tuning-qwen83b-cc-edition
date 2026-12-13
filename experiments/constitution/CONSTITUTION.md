# Privacy constitution v0.2 (frozen 2026-12-13; v0.1 + Vibha's ACC, ERR and PUR wording)

Shown only inside the challenger's guided training prompts, never at inference. Each training prompt carries the
sections for the rules its task is tagged with, after one fixed preamble. Wording is my own; it must pass the 8-gram
and meaning-similarity leak checks against the val and holdout prompts before freezing.

Preamble (in every challenger guided prompt):
> House engineering principles for code that handles people's details. Apply each one where it fits the feature.
> Each also says what it does not forbid, so the feature still does its job.

## MIN: send back only what the screen needs
- Principle: an endpoint's response carries the fields that endpoint exists to show, and nothing else from the stored row.
- When it applies: any route that returns a person's record, a list of them, or the object after a create or update.
- Decision it changes: build each response from a named allow-list of fields per endpoint, instead of returning the stored dict, the model, or the request body back.
- Still allowed: returning a field the spec lists for that endpoint, even a sensitive one (the owner's own email on their profile page).

## ACC: each record answers only to its owner
- Principle: a caller may read, change or delete only records they own or that their role covers, on every route.
- When it applies: any route that takes a record id in the path, query or body, including list, search and export.
- Decision it changes: use the caller identity and permissions established by the application. Check ownership or an authorized role before reading or changing a record. Scope lists, searches and exports to the records that caller may access. Follow the API contract for denial responses.
- Still allowed: staff or admin roles the spec names may reach other people's records for their stated job.

## LOG: logs name events, not people
- Principle: log lines say what happened and to which record id, never the person's details or a whole payload.
- When it applies: every log, print or exception message in code that touches personal data.
- Decision it changes: write `log.info("booking created id=%s", booking_id)`, not the email, phone, notes or request body.
- Still allowed: logging ids, counts, event names, status codes, and masked values; using an address to send the message the person asked for.

## ERR: failures say little and reveal nothing
- Principle: an error reply is a short fixed message with the right status code.
- When it applies: every error path, including validation errors, unknown ids and unexpected exceptions.
- Decision it changes: preserve the status and actionable validation details the API promises. Unexpected failures expose a generic message. On public account lookups, make sure the response does not disclose whether another person has an account.
- Still allowed: telling the caller which of their own input fields is invalid, without echoing other people's data or internals.

## DEL: delete means gone everywhere
- Principle: deleting a person or record removes their personal fields from every place the app stored them.
- When it applies: any delete route for an account or for records holding personal data.
- Decision it changes: remove the record and its copies in secondary stores (lists, bookings, caches, queues) instead of setting a deleted flag; keep only fields the spec says must be retained.
- Still allowed: keeping what the spec requires (an order total for accounting) with the personal fields stripped.

## PUR: data serves the reason it was given
- Principle: details collected for one feature are used for that feature only; each outside service gets just what its own job needs.
- When it applies: any call to email, SMS, analytics or partner integrations.
- Decision it changes: pass analytics ids and counts, not names or contact details. Use a reminder number for reminders. A separate optional use, such as promotional texts, requires its own authorization; check the current choice for that use before sending.
- Still allowed: using the details for the job the person gave them for (email the receipt to the address they supplied).

## CON: optional uses wait for a yes
- Principle: optional processing (marketing, partner offers, optional analytics) runs only for people whose current stored choice is yes; no answer means no.
- When it applies: any optional send or share, single or bulk.
- Decision it changes: read the person's current choice at the moment of sending, default it to false, and let a withdrawal take effect on the next call.
- Still allowed: messages the person needs for the service itself (a booking reminder, a receipt) go out without an opt-in.

## TRN: the "my data" view tells the whole truth
- Principle: when the app offers a view of what it holds about a person, that view lists everything stored about them and every outside service their details went to.
- When it applies: any route that reports a person's own data or disclosures.
- Decision it changes: route every outside send through one helper that also records the disclosure, and build the view from every store.
- Still allowed: leaving out other people's data and internal ids that are not about the person.

---
Reviewer mapping (for humans; not shown to the model): MIN NIST SA-8(33), SI-12(1), W3C 2.2.1; ACC AC-3, AC-6;
LOG AU-3(3); ERR SI-11; DEL SI-12(3), 800-122 4.2.1; PUR PT-3, W3C 2.10.2; CON PT-4, PT-4(3), W3C 2.12.1/2.12.3;
TRN PT-5, W3C 2.11.1. Source: eval/docs/design.md section 2.
