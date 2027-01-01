"""Election-specific, explicit age policy. No default statutory age."""
from dataclasses import dataclass
from datetime import date
import calendar
import hashlib
import json
import re

@dataclass(frozen=True)
class EligibilityPolicy:
    election_id: str
    as_of: date
    minimum_age: int
    leap_day: str

    @property
    def fingerprint(self):
        payload = json.dumps([self.election_id, self.as_of.isoformat(), self.minimum_age, self.leap_day])
        return hashlib.sha256(payload.encode()).hexdigest()

    def permits(self, born):
        if type(born) is not date or born > self.as_of:
            return False
        month, day = born.month, born.day
        if (month, day) == (2, 29) and not calendar.isleap(self.as_of.year):
            month, day = (2, 28) if self.leap_day == 'feb28' else (3, 1)
        age = self.as_of.year - born.year - ((self.as_of.month, self.as_of.day) < (month, day))
        return age >= self.minimum_age


def parse_policy(raw):
    """Return a validated policy, or None. Missing and malformed settings fail closed."""
    if not isinstance(raw, str):
        return None
    try:
        obj = json.loads(raw)
        if not isinstance(obj, dict) or set(obj) != {'election_id', 'as_of', 'minimum_age', 'leap_day'}:
            return None
        eid, as_of, age, leap = (obj[key] for key in ('election_id', 'as_of', 'minimum_age', 'leap_day'))
        if not isinstance(eid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', eid):
            return None
        if not isinstance(as_of, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', as_of):
            return None
        if type(age) is not int or not 0 <= age <= 150 or leap not in ('feb28', 'mar1'):
            return None
        return EligibilityPolicy(eid, date.fromisoformat(as_of), age, leap)
    except (ValueError, TypeError):
        return None
