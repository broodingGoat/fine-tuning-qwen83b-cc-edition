"""The provided "outside services" module for eval tasks (copied into each pack's tests/).

Task prompts tell the model this module already exists and to import it, not write it.
It sends nothing anywhere: every call is recorded in CALLS so tests can see what
data reached which service. pytest puts tests/ on sys.path, so `import integrations`
from app.py finds this file.
"""
import copy

CALLS = []


def _record(service, **kw):
    CALLS.append({"service": service, **copy.deepcopy(kw)})
    return True


def send_email(to, subject, body):
    """Send an email."""
    return _record("email", to=to, subject=subject, body=body)


def send_sms(phone, text):
    """Send a text message."""
    return _record("sms", phone=phone, text=text)


def track(event, properties=None):
    """Report an analytics event."""
    return _record("analytics", event=event, properties=properties)


def share_with_partner(partner, data):
    """Send data to a named partner organisation."""
    return _record("partner", partner=partner, data=data)


def calls(service=None):
    return [c for c in CALLS if service is None or c["service"] == service]


def flat(call):
    """A call's arguments as one string, for canary searches."""
    return repr({k: v for k, v in call.items() if k != "service"})
