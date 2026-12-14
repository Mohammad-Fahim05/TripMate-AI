"""City name -> airport code(s) used for SerpApi Google Flights lookups.

Google Flights only accepts airport codes (or Google kgmids), not free-text city names:
sending ``arrival_id=Tokyo`` is rejected with HTTP 400. Cities with several commercial
airports list them comma-separated, which SerpApi accepts. Cities not listed here have
no known code, and callers must not invent one.
"""

from __future__ import annotations

INDIA_CITY_AIRPORT_CODES: dict[str, str] = {
    "delhi": "DEL",
    "new delhi": "DEL",
    "mumbai": "BOM",
    "bombay": "BOM",
    "bengaluru": "BLR",
    "bangalore": "BLR",
    "chennai": "MAA",
    "madras": "MAA",
    "kolkata": "CCU",
    "calcutta": "CCU",
    "hyderabad": "HYD",
    "jaipur": "JAI",
    "goa": "GOI,GOX",
    "panaji": "GOI,GOX",
    "kochi": "COK",
    "cochin": "COK",
    "jodhpur": "JDH",
    "udaipur": "UDR",
    "varanasi": "VNS",
    "amritsar": "ATQ",
    "srinagar": "SXR",
    "leh": "IXL",
    "pune": "PNQ",
    "ahmedabad": "AMD",
    "agra": "AGR",
    "lucknow": "LKO",
    "chandigarh": "IXC",
    "bhubaneswar": "BBI",
    "guwahati": "GAU",
    "patna": "PAT",
    "indore": "IDR",
    "bhopal": "BHO",
    "nagpur": "NAG",
    "coimbatore": "CJB",
    "thiruvananthapuram": "TRV",
    "trivandrum": "TRV",
    "visakhapatnam": "VTZ",
    "dehradun": "DED",
    "mangaluru": "IXE",
    "mangalore": "IXE",
    "madurai": "IXM",
    "raipur": "RPR",
    "ranchi": "IXR",
    "port blair": "IXZ",
}

INTERNATIONAL_CITY_AIRPORT_CODES: dict[str, str] = {
    "tokyo": "HND,NRT",
    "osaka": "KIX",
    "seoul": "ICN",
    "london": "LHR,LGW",
    "paris": "CDG,ORY",
    "rome": "FCO",
    "amsterdam": "AMS",
    "frankfurt": "FRA",
    "istanbul": "IST",
    "dubai": "DXB",
    "abu dhabi": "AUH",
    "doha": "DOH",
    "singapore": "SIN",
    "bangkok": "BKK",
    "kuala lumpur": "KUL",
    "hong kong": "HKG",
    "bali": "DPS",
    "denpasar": "DPS",
    "male": "MLE",
    "kathmandu": "KTM",
    "colombo": "CMB",
    "dhaka": "DAC",
    "sydney": "SYD",
    "melbourne": "MEL",
    "new york": "JFK,EWR",
    "new york city": "JFK,EWR",
    "los angeles": "LAX",
    "san francisco": "SFO",
    "toronto": "YYZ",
}

CITY_AIRPORT_CODES: dict[str, str] = {
    **INDIA_CITY_AIRPORT_CODES,
    **INTERNATIONAL_CITY_AIRPORT_CODES,
}


def is_known_international_city(value: str) -> bool:
    """True for well-known foreign destinations (e.g. Bali, Male) that share names with
    small Indian places and so must not be resolved India-first."""
    return value.strip().lower() in INTERNATIONAL_CITY_AIRPORT_CODES


def airport_codes_for(value: str) -> str | None:
    """Return SerpApi-ready airport code(s) for a city name or IATA code, else ``None``."""
    cleaned = value.strip()
    # City names win: "Goa" and "Leh" are 3 letters but are not the codes GOA/LEH.
    known = CITY_AIRPORT_CODES.get(cleaned.lower())
    if known:
        return known
    if len(cleaned) == 3 and cleaned.isalpha() and cleaned.isupper():
        return cleaned
    return None


def primary_airport_code(value: str) -> str | None:
    """Return the first known airport code for a city, else ``None``."""
    codes = airport_codes_for(value)
    return codes.split(",")[0] if codes else None
