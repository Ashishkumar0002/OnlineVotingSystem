"""Approved demo eligibility rule: minimum age 18 at election start."""
from dataclasses import dataclass
from datetime import date
import calendar
import hashlib
import re


@dataclass(frozen=True)
class EligibilityPolicy:
    as_of: date

    @property
    def fingerprint(self):
        # Bind the authorization to the approved rule and configured start date.
        return hashlib.sha256(f'demo-18-mar1:{self.as_of.isoformat()}'.encode()).hexdigest()

    def permits(self, born):
        if type(born) is not date or born > self.as_of:
            return False
        month, day = born.month, born.day
        if (month, day) == (2, 29) and not calendar.isleap(self.as_of.year):
            month, day = (3, 1)
        age = self.as_of.year - born.year - ((self.as_of.month, self.as_of.day) < (month, day))
        return age >= 18


def parse_policy(start_date):
    """Return the demo rule for the actual configured ISO election start date."""
    if not isinstance(start_date, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', start_date):
        return None
    try:
        return EligibilityPolicy(date.fromisoformat(start_date))
    except ValueError:
        return None
