"""Canonical Indian city names and alias normalization for preferences & job matching."""

import re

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
