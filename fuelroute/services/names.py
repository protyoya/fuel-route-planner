"""Name normalisation shared by the offline geocoder and the runtime place lookup."""

import re

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
STATE_BY_NAME = {name.lower(): code for code, name in US_STATES.items()}

_WORD_SUBS = [
    (r"\bsaint\b", "st"),
    (r"\bste\b", "st"),
    (r"\bmount\b", "mt"),
    (r"\bfort\b", "ft"),
    (r"\bmc (?=\w)", "mc"),  # 'Mc Calla' == 'McCalla'
]
_NON_ALNUM = re.compile(r"[^a-z0-9 ]+")
_SPACES = re.compile(r"\s+")


def normalize_city(name: str) -> str:
    """Lowercase, unify common abbreviations and strip punctuation so that
    'St. Louis', 'Saint Louis' and 'ST LOUIS' all map to the same key."""
    s = name.lower().replace(".", " ").replace("-", " ").replace("'", "")
    s = _NON_ALNUM.sub(" ", s)
    s = _SPACES.sub(" ", s).strip()
    for pattern, repl in _WORD_SUBS:
        s = re.sub(pattern, repl, s)
    return s


def normalize_state(state: str) -> str | None:
    s = state.strip()
    if s.upper() in US_STATES:
        return s.upper()
    return STATE_BY_NAME.get(s.lower())
