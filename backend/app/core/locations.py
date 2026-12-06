"""Canonical Indian city names, alias normalization, and multi-part ATS job location parsing."""

import re
from dataclasses import dataclass

CANONICAL_INDIAN_CITIES: tuple[str, ...] = (
    "Bengaluru",
    "Hyderabad",
    "Pune",
    "Delhi NCR",
    "Mumbai",
    "Chennai",
    "Noida",
    "Gurugram",
    "Kolkata",
    "Ahmedabad",
    "Jaipur",
    "Kochi",
    "Thiruvananthapuram",
    "Chandigarh",
    "Indore",
    "Bhubaneswar",
    "Coimbatore",
    "Visakhapatnam",
    "Nagpur",
    "Vadodara",
    "Surat",
    "Mysuru",
)

CITY_ALIASES: dict[str, str] = {
    # Canonical lower -> Canonical
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "bangalore urban": "Bengaluru",
    "bengalooru": "Bengaluru",
    "blr": "Bengaluru",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
    "secunderabad": "Hyderabad",
    "pune": "Pune",
    "poona": "Pune",
    "delhi ncr": "Delhi NCR",
    "delhi-ncr": "Delhi NCR",
    "delhi / ncr": "Delhi NCR",
    "delhi": "Delhi NCR",
    "new delhi": "Delhi NCR",
    "ncr": "Delhi NCR",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "bom": "Mumbai",
    "chennai": "Chennai",
    "madras": "Chennai",
    "noida": "Noida",
    "greater noida": "Noida",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "ggn": "Gurugram",
    "kolkata": "Kolkata",
    "calcutta": "Kolkata",
    "ahmedabad": "Ahmedabad",
    "amdavad": "Ahmedabad",
    "jaipur": "Jaipur",
    "kochi": "Kochi",
    "cochin": "Kochi",
    "ernakulam": "Kochi",
    "thiruvananthapuram": "Thiruvananthapuram",
    "trivandrum": "Thiruvananthapuram",
    "chandigarh": "Chandigarh",
    "mohali": "Chandigarh",
    "panchkula": "Chandigarh",
    "indore": "Indore",
    "bhubaneswar": "Bhubaneswar",
    "bhubaneshwar": "Bhubaneswar",
    "coimbatore": "Coimbatore",
    "kovai": "Coimbatore",
    "visakhapatnam": "Visakhapatnam",
    "vizag": "Visakhapatnam",
    "nagpur": "Nagpur",
    "vadodara": "Vadodara",
    "baroda": "Vadodara",
    "surat": "Surat",
    "mysuru": "Mysuru",
    "mysore": "Mysuru",
}


_REMOTE_LOCATION_TOKENS = frozenset(
    {"remote", "wfh", "work from home", "work-from-home", "anywhere"}
)


def normalize_city_name(raw_city: str) -> str:
    """Resolve known city aliases (e.g. Bangalore -> Bengaluru) or clean custom names."""
    cleaned = re.sub(r"\s+", " ", raw_city.strip()).rstrip(",")
    if not cleaned:
        return ""
    if cleaned.lower() in _REMOTE_LOCATION_TOKENS:
        raise ValueError("Use remote_ok instead of entering 'remote' as a city location.")
    alias = CITY_ALIASES.get(cleaned.lower())
    if alias is not None:
        return alias
    return cleaned


def normalize_city_list(cities: list[str], *, max_items: int = 15) -> list[str]:
    """Normalize, deduplicate case-insensitively, and cap preferred city strings."""
    result: list[str] = []
    seen: set[str] = set()
    for raw in cities:
        norm = normalize_city_name(raw)
        if not norm:
            continue
        key = norm.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(norm[:80])
        if len(result) >= max_items:
            break
    return result


INDIAN_HUB_TO_CITY: dict[str, str] = {
    "whitefield": "Bengaluru",
    "koramangala": "Bengaluru",
    "indiranagar": "Bengaluru",
    "bellandur": "Bengaluru",
    "marathahalli": "Bengaluru",
    "electronic city": "Bengaluru",
    "hsr layout": "Bengaluru",
    "hsr": "Bengaluru",
    "manyata": "Bengaluru",
    "yelahanka": "Bengaluru",
    "sarjapur": "Bengaluru",
    "hitech city": "Hyderabad",
    "hi-tech city": "Hyderabad",
    "gachibowli": "Hyderabad",
    "madhapur": "Hyderabad",
    "kondapur": "Hyderabad",
    "banjara hills": "Hyderabad",
    "jubilee hills": "Hyderabad",
    "hinjewadi": "Pune",
    "kharadi": "Pune",
    "magarpatta": "Pune",
    "viman nagar": "Pune",
    "baner": "Pune",
    "powai": "Mumbai",
    "andheri": "Mumbai",
    "bandra": "Mumbai",
    "bkc": "Mumbai",
    "bandra kurla complex": "Mumbai",
    "lower parel": "Mumbai",
    "thane": "Mumbai",
    "navi mumbai": "Mumbai",
    "dlf cyber city": "Gurugram",
    "cyber city": "Gurugram",
    "udyog vihar": "Gurugram",
    "salt lake": "Kolkata",
    "rajarhat": "Kolkata",
    "guindy": "Chennai",
    "omr": "Chennai",
    "sholinganallur": "Chennai",
    "tidel park": "Chennai",
}

INDIAN_STATES_AND_UTS: frozenset[str] = frozenset(
    {
        "karnataka",
        "maharashtra",
        "telangana",
        "tamil nadu",
        "uttar pradesh",
        "haryana",
        "west bengal",
        "gujarat",
        "rajasthan",
        "kerala",
        "delhi",
        "punjab",
        "madhya pradesh",
        "odisha",
        "andhra pradesh",
        "assam",
        "bihar",
        "jharkhand",
        "chhattisgarh",
        "uttarakhand",
        "goa",
        "chandigarh",
        "puducherry",
        "himachal pradesh",
    }
)

_COUNTRY_ALIASES: dict[str, str] = {
    "india": "India",
    "united states": "United States",
    "united states of america": "United States",
    "usa": "United States",
    "u.s.": "United States",
    "u.s.a.": "United States",
    "us": "United States",
    "united kingdom": "United Kingdom",
    "uk": "United Kingdom",
    "u.k.": "United Kingdom",
    "canada": "Canada",
    "germany": "Germany",
    "singapore": "Singapore",
    "ireland": "Ireland",
    "netherlands": "Netherlands",
    "australia": "Australia",
    "japan": "Japan",
    "france": "France",
    "united arab emirates": "United Arab Emirates",
    "uae": "United Arab Emirates",
}

_US_STATE_CODES: frozenset[str] = frozenset(
    {
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "DC",
    }
)

_WORKPLACE_NOISE_TOKENS: frozenset[str] = frozenset(
    {"hybrid", "onsite", "on-site", "on site", "in-office", "in office", "office"}
)
_EXTENDED_REMOTE_TOKENS: frozenset[str] = _REMOTE_LOCATION_TOKENS | frozenset({"distributed"})
_APAC_MARKERS: frozenset[str] = frozenset(
    {"apac", "asia pacific", "asia-pacific", "south asia", "india & apac", "sea & india"}
)
_NON_INDIA_REGION_MARKERS: frozenset[str] = frozenset(
    {"emea", "amer", "americas", "latam", "north america", "europe", "eu", "anz"}
)
_PAREN_SEGMENT_RE = re.compile(r"\(([^)]+)\)")
_TOKEN_SPLIT_RE = re.compile(r"[,/|;·•]+|\s+[-—]\s+")


@dataclass(frozen=True, slots=True)
class ParsedJobLocation:
    """Structured location output derived from raw ATS/feed strings."""

    city: str | None
    country: str | None
    is_remote: bool
    india_eligible: bool
    location_raw: str


def _extract_location_tokens(raw_location: str) -> list[str]:
    """Split multi-part location strings and parenthetical tags into clean ordered tokens."""
    parts: list[str] = []
    paren_items = _PAREN_SEGMENT_RE.findall(raw_location)
    base_text = _PAREN_SEGMENT_RE.sub(" ", raw_location)
    for segment in _TOKEN_SPLIT_RE.split(base_text):
        cleaned = re.sub(r"\s+", " ", segment.strip()).strip(" .,-")
        if cleaned:
            parts.append(cleaned)
    for item in paren_items:
        for segment in _TOKEN_SPLIT_RE.split(item):
            cleaned = re.sub(r"\s+", " ", segment.strip()).strip(" .,-")
            if cleaned:
                parts.append(cleaned)
    return parts


def _resolve_indian_city_token(token: str) -> str | None:
    """Resolve a single token to a canonical Indian city via alias, tech hub, or hyphen prefix."""
    lower = token.lower()
    if lower in CITY_ALIASES:
        return CITY_ALIASES[lower]
    if lower in INDIAN_HUB_TO_CITY:
        return INDIAN_HUB_TO_CITY[lower]
    if "-" in lower:
        head = lower.split("-", 1)[0].strip()
        if head in CITY_ALIASES:
            return CITY_ALIASES[head]
    return None


def parse_job_location(
    raw_location: str | None,
    *,
    country_hint: str | None = None,
    workplace_type: str | None = None,
) -> ParsedJobLocation:
    """Parse multi-part ATS job location strings into canonical city, country, and eligibility."""
    location_raw = re.sub(r"\s+", " ", (raw_location or "").strip())[:255]
    tokens = _extract_location_tokens(location_raw)

    is_remote = (workplace_type or "").strip().lower() == "remote"
    indian_city: str | None = None
    fallback_city: str | None = None
    country: str | None = None
    has_india_from_hint = False
    has_india_from_text = False
    has_apac_marker = False
    has_non_india_country = False
    has_non_india_region = False

    hint_clean = (country_hint or "").strip()
    if hint_clean:
        hint_upper = hint_clean.upper()
        if hint_upper == "IN" or hint_clean.lower() == "india":
            country = "India"
            has_india_from_hint = True
        elif hint_clean.lower() in _COUNTRY_ALIASES:
            country = _COUNTRY_ALIASES[hint_clean.lower()]
            has_non_india_country = country != "India"
        elif len(hint_clean) == 2 and hint_clean.isalpha():
            country = hint_upper
            has_non_india_country = hint_upper != "IN"

    for token in tokens:
        lower = token.lower()

        if lower in _EXTENDED_REMOTE_TOKENS or any(
            lower.startswith(prefix + " ") or lower.endswith(" " + prefix)
            for prefix in ("remote", "anywhere")
        ):
            is_remote = True
            if lower.startswith("remote "):
                remainder = token[7:].strip(" -:,/")
                if remainder:
                    tokens.append(remainder)
                continue
            if lower in _EXTENDED_REMOTE_TOKENS:
                continue

        if lower in _WORKPLACE_NOISE_TOKENS:
            continue

        if lower in _APAC_MARKERS:
            has_apac_marker = True
            continue

        if lower in _NON_INDIA_REGION_MARKERS:
            has_non_india_region = True
            continue

        if lower == "india" or (
            token == "IN" and (len(tokens) == 1 or has_india_from_hint or has_india_from_text)
        ):
            country = "India"
            has_india_from_text = True
            continue

        resolved_india = _resolve_indian_city_token(token)
        if resolved_india is not None:
            if indian_city is None:
                indian_city = resolved_india
            country = "India"
            has_india_from_text = True
            continue

        if lower in INDIAN_STATES_AND_UTS:
            country = "India"
            has_india_from_text = True
            continue

        if lower in _COUNTRY_ALIASES:
            mapped_country = _COUNTRY_ALIASES[lower]
            if mapped_country == "India":
                has_india_from_text = True
                country = "India"
            else:
                has_non_india_country = True
                if not has_india_from_text and (country is None or has_india_from_hint):
                    country = mapped_country
            continue

        if token in _US_STATE_CODES and not has_india_from_text:
            # Handle ambiguous 'IN' (Indiana US) only when paired with a city, never alone
            if (country is None or has_india_from_hint) and not (
                token == "IN" and len(tokens) == 1
            ):
                country = "United States"
            has_non_india_country = True
            continue

        if fallback_city is None and len(token) >= 2:
            fallback_city = token[:120]

    city = indian_city if indian_city is not None else fallback_city
    if has_india_from_text:
        country = "India"
        india_eligible = True
    elif has_non_india_country:
        # Specific foreign country (even paired with APAC, e.g. "Remote, Japan, APAC") is ineligible
        india_eligible = False
    elif is_remote and has_apac_marker:
        # Pure region-wide APAC remote (e.g. "Remote - APAC" or "Remote (EMEA / APAC)") qualifies
        india_eligible = True
    elif has_non_india_region:
        india_eligible = False
    else:
        india_eligible = has_india_from_hint

    return ParsedJobLocation(
        city=city,
        country=country,
        is_remote=is_remote,
        india_eligible=india_eligible,
        location_raw=location_raw,
    )
