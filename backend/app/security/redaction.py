"""Remove personal data from free text before it leaves our control.

Users sometimes paste sensitive numbers into a request ("her PAN is ...,
account ..."). The workflow never needs them: tools look records up by
employee, customer or order ID. So before the request text is sent to the
language model, saved on a run or written to the audit trail, these are
replaced with a label such as [PAN].

Our own IDs (E102, C001, ORD-1001), months, dates and ordinary amounts are
left alone: none of them look like the patterns below.

Pattern matching cannot catch everything (a name, an address); it removes
the high-risk, well-structured identifiers. This is defence in depth, not a
substitute for keeping such data out of the system in the first place.
"""

import re

# Order matters: more specific patterns run first, so a card number is not
# reported as a bank account and an email's digits are not reported as a phone.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", re.IGNORECASE)),  # Indian tax ID
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", re.IGNORECASE)),  # Indian bank branch code
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b")),  # checked with the Luhn rule below
    # Indian national ID, as usually written (1234 5678 9012); 12 digits in a row
    # are more often an account number and are caught as BANK_ACCOUNT below.
    ("AADHAAR", re.compile(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b")),
    ("PHONE", re.compile(r"(?<![\w])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}\b")),  # Indian mobile
    ("BANK_ACCOUNT", re.compile(r"\b\d{9,18}\b")),
]


def _luhn_valid(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", number)]
    total = 0
    for i, digit in enumerate(reversed(digits)):
        if i % 2:
            digit = digit * 2 - 9 if digit * 2 > 9 else digit * 2
        total += digit
    return len(digits) >= 13 and total % 10 == 0


def redact(text: str) -> tuple[str, list[str]]:
    """Return the text with personal data replaced, and the kinds found (sorted, unique)."""
    found: set[str] = set()

    for label, pattern in _PATTERNS:
        def replace(match: re.Match[str], label: str = label) -> str:
            if label == "CARD" and not _luhn_valid(match.group(0)):
                return match.group(0)  # a long number that is not a card; later patterns may match it
            found.add(label)
            return f"[{label}]"

        text = pattern.sub(replace, text)

    return text, sorted(found)
