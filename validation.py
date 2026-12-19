import re
import unicodedata
from dataclasses import dataclass
from enum import Enum


class Status(str, Enum):
    VALID = 'valid'
    MISSING = 'missing'
    INVALID = 'invalid'
    INCOMPLETE = 'incomplete'
    UNCERTAIN = 'uncertain'


@dataclass(frozen=True)
class Check:
    status: Status
    reason: str
    value: str


FIELDS = ('name', 'email', 'phone', 'address')


def check(field: str, raw: str | None) -> Check:
    value = ' '.join((raw or '').split())
    def result(status, reason, normalized=value):
        return Check(status, reason, normalized)

    if not value or value.casefold() in {'n/a', 'none', 'unknown', 'not provided', '-'}:
        return result(Status.MISSING, 'No usable value is available.')
    if field == 'name':
        if not any(c.isalpha() for c in value) or any(c.isdigit() for c in value):
            return result(Status.INVALID, 'Name must contain letters and no digits.')
        if len(value) == 1 or any(not (c.isalpha() or c.isspace() or c in "-.'’" or unicodedata.category(c).startswith('M')) for c in value):
            return result(Status.UNCERTAIN, 'The name is unusual; confirm the spelling.')
        return result(Status.VALID, 'Name looks reasonable.')
    if field == 'email':
        # Common email syntax, not a mailbox or deliverability check.
        if len(value) > 254 or value.count('@') != 1:
            return result(Status.INVALID, 'Enter an email in the form name@example.com.')
        local, domain = value.rsplit('@', 1)
        labels = domain.split('.')
        if (not local or len(local) > 64 or local.startswith('.') or local.endswith('.') or '..' in local
                or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
                or len(labels) < 2 or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', x) for x in labels)
                or not re.fullmatch(r'[A-Za-z]{2,63}', labels[-1])):
            return result(Status.INVALID, 'The email does not match the supported email format.')
        normalized = local + '@' + domain.lower()
        if domain.lower() in {'gmial.com', 'gamil.com', 'gmai.com', 'yaho.com', 'outlok.com', 'hotmial.com'}:
            return result(Status.UNCERTAIN, 'The domain may contain a typo. Please confirm it.', normalized)
        return result(Status.VALID, 'Email format is acceptable.', normalized)
    if field == 'phone':
        compact = re.sub(r'[\s()-]', '', value)
        if compact.startswith('+91'):
            compact = compact[3:]
        if not re.fullmatch(r'[6-9][0-9]{9}', compact):
            return result(Status.INVALID, 'Enter a 10-digit Indian mobile number, optionally with +91.')
        if len(set(compact)) == 1 or compact == '9876543210':
            return result(Status.UNCERTAIN, 'This number looks like a possible placeholder.', '+91' + compact)
        return result(Status.VALID, 'Mobile number format is acceptable.', '+91' + compact)
    if field == 'address':
        if not any(c.isalpha() for c in value):
            return result(Status.INVALID, 'Enter a readable address.')
        parts = [p.strip() for p in value.split(',') if p.strip()]
        pin = re.search(r'\b[1-9][0-9]{5}\b', value)
        if len(value.split()) <= 2 and len(parts) == 1:
            return result(Status.INCOMPLETE, 'Provide more than just a city or locality.')
        if len(parts) >= 3 and pin and any(c.isalpha() for c in parts[0]) and any(c.isalpha() for c in parts[1]):
            return result(Status.VALID, 'Address appears sufficiently detailed for this demo.')
        return result(Status.UNCERTAIN, 'Address may be complete, but the format is ambiguous. Confirm or add details.')
    raise ValueError('Unsupported field')


def question(field: str, status: Status) -> str:
    if status == Status.UNCERTAIN:
        return f'Can you confirm your {field}, or provide the correct value?'
    if field == 'address':
        return 'Could you provide your full address, including locality, city, state and PIN code?'
    if status == Status.MISSING:
        return f'Could you provide your {field}?'
    return f'Could you provide a correct {field}?'
