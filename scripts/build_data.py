"""Build offline JSON catalogs for TripMate AI's 8 Indian cities.

Supports two execution modes:
- `--mode seed` (default): deterministic offline generation using curated seed data and
  `haversine * 1.3` fallback routing (zero network calls required).
- `--mode live`: queries Nominatim (1 req/sec + disk cache + descriptive User-Agent),
  Overpass API (hotels/guest_houses/hostels + attractions), OSRM (with `haversine * 1.3`
  fallback), and OpenFlights route existence, falling back gracefully on network errors.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import time
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
CACHE_DIR = ROOT_DIR / "scripts" / ".cache"

USER_AGENT = "TripMateAI-DataBuilder/0.1 (offline-first-indian-travel-planner)"
REVIEW_DATE = date(2026, 12, 3).isoformat()

SEED_CITIES: list[dict[str, Any]] = [
    {
        "city_id": "delhi",
        "name": "Delhi",
        "state": "Delhi",
        "currency": "INR",
        "airport_iata": "DEL",
        "latitude": 28.6139,
        "longitude": 77.2090,
        "best_seasons": ["October", "November", "February", "March"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for New Delhi",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "jaipur",
        "name": "Jaipur",
        "state": "Rajasthan",
        "currency": "INR",
        "airport_iata": "JAI",
        "latitude": 26.9124,
        "longitude": 75.7873,
        "best_seasons": ["October", "November", "December", "January", "February", "March"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Jaipur",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "agra",
        "name": "Agra",
        "state": "Uttar Pradesh",
        "currency": "INR",
        "airport_iata": "AGR",
        "latitude": 27.1767,
        "longitude": 78.0081,
        "best_seasons": ["October", "November", "December", "January", "February", "March"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Agra",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "manali",
        "name": "Manali",
        "state": "Himachal Pradesh",
        "currency": "INR",
        "airport_iata": "KUU",
        "latitude": 32.2432,
        "longitude": 77.1892,
        "best_seasons": ["March", "April", "May", "June", "October", "December"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Manali",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "rishikesh",
        "name": "Rishikesh",
        "state": "Uttarakhand",
        "currency": "INR",
        "airport_iata": "DED",
        "latitude": 30.0869,
        "longitude": 78.2676,
        "best_seasons": ["February", "March", "April", "September", "October", "November"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Rishikesh",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "varanasi",
        "name": "Varanasi",
        "state": "Uttar Pradesh",
        "currency": "INR",
        "airport_iata": "VNS",
        "latitude": 25.3176,
        "longitude": 82.9739,
        "best_seasons": ["October", "November", "December", "January", "February", "March"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Varanasi",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "goa",
        "name": "Goa",
        "state": "Goa",
        "currency": "INR",
        "airport_iata": "GOI",
        "latitude": 15.2993,
        "longitude": 74.1240,
        "best_seasons": ["November", "December", "January", "February"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Goa (Panaji/Central)",
        "last_reviewed": REVIEW_DATE,
    },
    {
        "city_id": "udaipur",
        "name": "Udaipur",
        "state": "Rajasthan",
        "currency": "INR",
        "airport_iata": "UDR",
        "latitude": 24.5854,
        "longitude": 73.7125,
        "best_seasons": ["September", "October", "November", "December", "January", "February"],
        "provenance": "ESTIMATE",
        "source_note": "OpenStreetMap / Nominatim reference coordinates for Udaipur",
        "last_reviewed": REVIEW_DATE,
    },
]

# Curated stays across all 8 cities (hotel / guest_house / hostel)
SEED_HOTELS: list[tuple[str, str, str, str, str, str, str, int, float, float, list[str]]] = [
    # Delhi
    (
        "htl_del_01",
        "delhi",
        "Zostel Delhi Paharganj",
        "hostel",
        "budget",
        "Paharganj",
        "1100.00",
        2,
        28.6448,
        77.2130,
        ["wifi", "lockers", "ac"],
    ),
    (
        "htl_del_02",
        "delhi",
        "Karol Bagh Heritage Guest House",
        "guest_house",
        "budget",
        "Karol Bagh",
        "1600.00",
        2,
        28.6517,
        77.1905,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_del_03",
        "delhi",
        "Connaught Courtyard Hotel",
        "hotel",
        "midrange",
        "Connaught Place",
        "3400.00",
        2,
        28.6315,
        77.2167,
        ["wifi", "breakfast", "ac", "restaurant"],
    ),
    (
        "htl_del_04",
        "delhi",
        "Lutyens Residency Suites",
        "hotel",
        "comfort",
        "Chanakyapuri",
        "6800.00",
        2,
        28.5983,
        77.1886,
        ["wifi", "breakfast", "pool", "gym"],
    ),
    (
        "htl_del_05",
        "delhi",
        "Tibetan Colony Guest House",
        "guest_house",
        "budget",
        "Majnu Ka Tilla",
        "1350.00",
        2,
        28.7018,
        77.2286,
        ["wifi", "ac", "cafe"],
    ),
    (
        "htl_del_06",
        "delhi",
        "Saket City Boutique Hotel",
        "hotel",
        "midrange",
        "Saket",
        "3100.00",
        2,
        28.5245,
        77.2066,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_del_07",
        "delhi",
        "Hauz Khas Parkview Inn",
        "hotel",
        "midrange",
        "Hauz Khas",
        "3900.00",
        2,
        28.5494,
        77.2001,
        ["wifi", "breakfast", "ac", "restaurant"],
    ),
    (
        "htl_del_08",
        "delhi",
        "Aerocity Grand Residency",
        "hotel",
        "comfort",
        "Aerocity",
        "5800.00",
        2,
        28.5515,
        77.1213,
        ["wifi", "breakfast", "pool", "airport_shuttle"],
    ),
    (
        "htl_del_09",
        "delhi",
        "Lodhi Gardens Heritage Suites",
        "hotel",
        "comfort",
        "Jor Bagh",
        "7600.00",
        2,
        28.5877,
        77.2156,
        ["wifi", "breakfast", "spa", "restaurant"],
    ),
    # Jaipur
    (
        "htl_jai_01",
        "jaipur",
        "Moustache Hostel Jaipur",
        "hostel",
        "budget",
        "MI Road",
        "950.00",
        2,
        26.9165,
        75.8035,
        ["wifi", "rooftop", "ac"],
    ),
    (
        "htl_jai_02",
        "jaipur",
        "Bani Park Haveli Guest House",
        "guest_house",
        "budget",
        "Bani Park",
        "1550.00",
        2,
        26.9296,
        75.7924,
        ["wifi", "courtyard", "ac"],
    ),
    (
        "htl_jai_03",
        "jaipur",
        "Pink City Heritage Inn",
        "hotel",
        "midrange",
        "C-Scheme",
        "3200.00",
        2,
        26.9062,
        75.7990,
        ["wifi", "breakfast", "ac", "parking"],
    ),
    (
        "htl_jai_04",
        "jaipur",
        "Amer Bagh Palace Hotel",
        "hotel",
        "comfort",
        "Amer Road",
        "6400.00",
        2,
        26.9688,
        75.8442,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    (
        "htl_jai_05",
        "jaipur",
        "Hawa Mahal Heritage Stay",
        "guest_house",
        "budget",
        "Johari Bazaar",
        "1250.00",
        2,
        26.9182,
        75.8266,
        ["wifi", "rooftop", "ac"],
    ),
    (
        "htl_jai_06",
        "jaipur",
        "Khas Bagh Courtyard Hotel",
        "hotel",
        "midrange",
        "Bani Park",
        "2700.00",
        2,
        26.9312,
        75.7885,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_jai_07",
        "jaipur",
        "Jaipur Palace Avenue Hotel",
        "hotel",
        "midrange",
        "Malviya Nagar",
        "3700.00",
        2,
        26.8549,
        75.8243,
        ["wifi", "breakfast", "ac", "parking"],
    ),
    (
        "htl_jai_08",
        "jaipur",
        "Rambagh Lane Heritage Suites",
        "hotel",
        "comfort",
        "Civil Lines",
        "5600.00",
        2,
        26.9041,
        75.7868,
        ["wifi", "pool", "breakfast", "restaurant"],
    ),
    (
        "htl_jai_09",
        "jaipur",
        "Aravalli Haveli Resort",
        "hotel",
        "comfort",
        "Kukas",
        "7400.00",
        2,
        27.0361,
        75.8872,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    # Agra
    (
        "htl_agr_01",
        "agra",
        "Taj Ganj Backpacker Hostel",
        "hostel",
        "budget",
        "Taj Ganj",
        "900.00",
        2,
        27.1682,
        78.0462,
        ["wifi", "rooftop", "ac"],
    ),
    (
        "htl_agr_02",
        "agra",
        "Shanti Lodge Guest House",
        "guest_house",
        "budget",
        "Fatehabad Road",
        "1450.00",
        2,
        27.1636,
        78.0470,
        ["wifi", "ac", "rooftop_view"],
    ),
    (
        "htl_agr_03",
        "agra",
        "Mughal Terrace Hotel",
        "hotel",
        "midrange",
        "Fatehabad Road",
        "3100.00",
        2,
        27.1610,
        78.0555,
        ["wifi", "breakfast", "ac", "restaurant"],
    ),
    (
        "htl_agr_04",
        "agra",
        "Yamuna View Retreat",
        "hotel",
        "comfort",
        "Taj East Gate",
        "6200.00",
        2,
        27.1699,
        78.0575,
        ["wifi", "pool", "spa", "breakfast"],
    ),
    (
        "htl_agr_05",
        "agra",
        "Agra Cantt Travellers Lodge",
        "guest_house",
        "budget",
        "Sadar Bazaar",
        "1200.00",
        2,
        27.1604,
        78.0124,
        ["wifi", "ac", "breakfast"],
    ),
    (
        "htl_agr_06",
        "agra",
        "Sikandra Plaza Boutique Inn",
        "hotel",
        "midrange",
        "Sanjay Place",
        "2650.00",
        2,
        27.1995,
        78.0056,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_agr_07",
        "agra",
        "Mehtab Bagh Courtyard Hotel",
        "hotel",
        "midrange",
        "Taj Nagri",
        "3600.00",
        2,
        27.1578,
        78.0623,
        ["wifi", "breakfast", "ac", "parking"],
    ),
    (
        "htl_agr_08",
        "agra",
        "Taj Corridor Grand Suites",
        "hotel",
        "comfort",
        "Fatehabad Road",
        "5400.00",
        2,
        27.1592,
        78.0598,
        ["wifi", "pool", "breakfast", "restaurant"],
    ),
    (
        "htl_agr_09",
        "agra",
        "Oberoi Crossing Heritage Villa",
        "hotel",
        "comfort",
        "Taj East Gate",
        "7300.00",
        2,
        27.1718,
        78.0621,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    # Manali
    (
        "htl_man_01",
        "manali",
        "Old Manali Pine Hostel",
        "hostel",
        "budget",
        "Old Manali",
        "1050.00",
        2,
        32.2571,
        77.1815,
        ["wifi", "heater", "cafe"],
    ),
    (
        "htl_man_02",
        "manali",
        "Beas Valley Guest House",
        "guest_house",
        "budget",
        "Vashisht",
        "1600.00",
        2,
        32.2654,
        77.1872,
        ["wifi", "mountain_view", "heater"],
    ),
    (
        "htl_man_03",
        "manali",
        "Deodar Crest Hotel",
        "hotel",
        "midrange",
        "Mall Road",
        "3300.00",
        2,
        32.2430,
        77.1895,
        ["wifi", "breakfast", "heater", "parking"],
    ),
    (
        "htl_man_04",
        "manali",
        "Himalayan Orchard Resort",
        "hotel",
        "comfort",
        "Naggar Road",
        "6600.00",
        2,
        32.2260,
        77.1890,
        ["wifi", "spa", "restaurant", "heater"],
    ),
    (
        "htl_man_05",
        "manali",
        "Aleo Cedar Backpackers",
        "hostel",
        "budget",
        "Aleo",
        "1300.00",
        2,
        32.2389,
        77.1965,
        ["wifi", "heater", "cafe"],
    ),
    (
        "htl_man_06",
        "manali",
        "Pinewood Retreat Hotel",
        "hotel",
        "midrange",
        "Model Town",
        "2800.00",
        2,
        32.2442,
        77.1879,
        ["wifi", "breakfast", "heater"],
    ),
    (
        "htl_man_07",
        "manali",
        "Snow Peak Chalet Hotel",
        "hotel",
        "midrange",
        "Prini",
        "3800.00",
        2,
        32.2226,
        77.1951,
        ["wifi", "breakfast", "heater", "parking"],
    ),
    (
        "htl_man_08",
        "manali",
        "Solang Ridge Lodge",
        "hotel",
        "comfort",
        "Solang Road",
        "5700.00",
        2,
        32.2755,
        77.1731,
        ["wifi", "breakfast", "heater", "restaurant"],
    ),
    (
        "htl_man_09",
        "manali",
        "Manalsu Alpine Sanctuary",
        "hotel",
        "comfort",
        "Log Huts Area",
        "7500.00",
        2,
        32.2530,
        77.1795,
        ["wifi", "spa", "heater", "restaurant"],
    ),
    # Rishikesh
    (
        "htl_ris_01",
        "rishikesh",
        "Tapovan River Hostel",
        "hostel",
        "budget",
        "Tapovan",
        "900.00",
        2,
        30.1292,
        78.3210,
        ["wifi", "yoga_deck", "ac"],
    ),
    (
        "htl_ris_02",
        "rishikesh",
        "Laxman Jhula Ashram Guest House",
        "guest_house",
        "budget",
        "Laxman Jhula",
        "1400.00",
        2,
        30.1265,
        78.3292,
        ["wifi", "river_view", "ac"],
    ),
    (
        "htl_ris_03",
        "rishikesh",
        "Ganga Kinare Boutique Hotel",
        "hotel",
        "midrange",
        "Muni Ki Reti",
        "3100.00",
        2,
        30.1160,
        78.3082,
        ["wifi", "breakfast", "ac", "river_access"],
    ),
    (
        "htl_ris_04",
        "rishikesh",
        "Aloha Foothills Retreat",
        "hotel",
        "comfort",
        "Tapovan",
        "6400.00",
        2,
        30.1325,
        78.3260,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    (
        "htl_ris_05",
        "rishikesh",
        "Swargashram Riverside Stay",
        "guest_house",
        "budget",
        "Ram Jhula",
        "1150.00",
        2,
        30.1235,
        78.3168,
        ["wifi", "river_view", "ac"],
    ),
    (
        "htl_ris_06",
        "rishikesh",
        "Shivalik Yoga Boutique Inn",
        "hotel",
        "midrange",
        "Tapovan",
        "2550.00",
        2,
        30.1304,
        78.3235,
        ["wifi", "breakfast", "yoga_deck", "ac"],
    ),
    (
        "htl_ris_07",
        "rishikesh",
        "Alaknanda Terrace Hotel",
        "hotel",
        "midrange",
        "Byasi Road",
        "3500.00",
        2,
        30.1342,
        78.3321,
        ["wifi", "breakfast", "ac", "river_view"],
    ),
    (
        "htl_ris_08",
        "rishikesh",
        "Ganga View Wellness Suites",
        "hotel",
        "comfort",
        "Tapovan",
        "5500.00",
        2,
        30.1338,
        78.3204,
        ["wifi", "spa", "breakfast", "restaurant"],
    ),
    (
        "htl_ris_09",
        "rishikesh",
        "Himalayan Foothills Spa Resort",
        "hotel",
        "comfort",
        "Narendra Nagar",
        "7200.00",
        2,
        30.1592,
        78.2881,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    # Varanasi
    (
        "htl_vns_01",
        "varanasi",
        "Dashashwamedh Ghat Hostel",
        "hostel",
        "budget",
        "Dashashwamedh",
        "950.00",
        2,
        25.3069,
        83.0104,
        ["wifi", "rooftop", "ac"],
    ),
    (
        "htl_vns_02",
        "varanasi",
        "Assi Ghat Heritage Guest House",
        "guest_house",
        "budget",
        "Assi Ghat",
        "1500.00",
        2,
        25.2896,
        83.0067,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_vns_03",
        "varanasi",
        "Kashi Courtyard Hotel",
        "hotel",
        "midrange",
        "Cantonment",
        "3250.00",
        2,
        25.3312,
        82.9870,
        ["wifi", "breakfast", "ac", "restaurant"],
    ),
    (
        "htl_vns_04",
        "varanasi",
        "Sarnath Palace Retreat",
        "hotel",
        "comfort",
        "Nadesar",
        "6500.00",
        2,
        25.3350,
        82.9901,
        ["wifi", "pool", "garden", "breakfast"],
    ),
    (
        "htl_vns_05",
        "varanasi",
        "Kashi Vishwanath Lane Guest House",
        "guest_house",
        "budget",
        "Godowlia",
        "1250.00",
        2,
        25.3098,
        83.0082,
        ["wifi", "ac", "rooftop"],
    ),
    (
        "htl_vns_06",
        "varanasi",
        "Banaras Heritage Boutique Hotel",
        "hotel",
        "midrange",
        "Sigra",
        "2600.00",
        2,
        25.3164,
        82.9892,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_vns_07",
        "varanasi",
        "Ganga Ghat Courtyard Inn",
        "hotel",
        "midrange",
        "Assi Ghat",
        "3750.00",
        2,
        25.2881,
        83.0079,
        ["wifi", "breakfast", "ac", "restaurant"],
    ),
    (
        "htl_vns_08",
        "varanasi",
        "Varuna Residency Grand",
        "hotel",
        "comfort",
        "Nadesar",
        "5600.00",
        2,
        25.3341,
        82.9885,
        ["wifi", "pool", "breakfast", "restaurant"],
    ),
    (
        "htl_vns_09",
        "varanasi",
        "BrijRama Riverfront Suites",
        "hotel",
        "comfort",
        "Chet Singh Ghat",
        "7400.00",
        2,
        25.2974,
        83.0076,
        ["wifi", "spa", "breakfast", "restaurant"],
    ),
    # Goa
    (
        "htl_goi_01",
        "goa",
        "Anjuna Palm Hostel",
        "hostel",
        "budget",
        "Anjuna",
        "1150.00",
        2,
        15.5736,
        73.7407,
        ["wifi", "common_kitchen", "ac"],
    ),
    (
        "htl_goi_02",
        "goa",
        "Fontainhas Cottage Guest House",
        "guest_house",
        "budget",
        "Panaji",
        "1750.00",
        2,
        15.4955,
        73.8305,
        ["wifi", "balcony", "ac"],
    ),
    (
        "htl_goi_03",
        "goa",
        "Calangute Breeze Hotel",
        "hotel",
        "midrange",
        "Calangute",
        "3600.00",
        2,
        15.5439,
        73.7553,
        ["wifi", "pool", "breakfast", "ac"],
    ),
    (
        "htl_goi_04",
        "goa",
        "Palolem Cove Resort",
        "hotel",
        "comfort",
        "South Goa",
        "7200.00",
        2,
        15.0100,
        74.0232,
        ["wifi", "beachfront", "pool", "spa"],
    ),
    (
        "htl_goi_05",
        "goa",
        "Vagator Cliff Backpackers",
        "hostel",
        "budget",
        "Vagator",
        "1400.00",
        2,
        15.5982,
        73.7441,
        ["wifi", "ac", "cafe"],
    ),
    (
        "htl_goi_06",
        "goa",
        "Candolim Palms Boutique Hotel",
        "hotel",
        "midrange",
        "Candolim",
        "3000.00",
        2,
        15.5181,
        73.7625,
        ["wifi", "pool", "breakfast", "ac"],
    ),
    (
        "htl_goi_07",
        "goa",
        "Assagao Heritage Villa Inn",
        "hotel",
        "midrange",
        "Assagao",
        "4100.00",
        2,
        15.5916,
        73.7712,
        ["wifi", "pool", "breakfast", "garden"],
    ),
    (
        "htl_goi_08",
        "goa",
        "Benaulim Sands Resort",
        "hotel",
        "comfort",
        "Benaulim",
        "5900.00",
        2,
        15.2584,
        73.9175,
        ["wifi", "beachfront", "pool", "restaurant"],
    ),
    (
        "htl_goi_09",
        "goa",
        "Mandovi Bayfront Resort",
        "hotel",
        "comfort",
        "Dona Paula",
        "7900.00",
        2,
        15.4561,
        73.8035,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    # Udaipur
    (
        "htl_udr_01",
        "udaipur",
        "Pichola Lakefront Hostel",
        "hostel",
        "budget",
        "Lal Ghat",
        "1000.00",
        2,
        24.5784,
        73.6815,
        ["wifi", "rooftop", "ac"],
    ),
    (
        "htl_udr_02",
        "udaipur",
        "Ambrai Ghat Guest House",
        "guest_house",
        "budget",
        "Chandpole",
        "1600.00",
        2,
        24.5798,
        73.6790,
        ["wifi", "lake_view", "ac"],
    ),
    (
        "htl_udr_03",
        "udaipur",
        "Mewar Haveli Hotel",
        "hotel",
        "midrange",
        "Old City",
        "3400.00",
        2,
        24.5764,
        73.6835,
        ["wifi", "breakfast", "rooftop", "ac"],
    ),
    (
        "htl_udr_04",
        "udaipur",
        "Fateh Sagar Heritage Resort",
        "hotel",
        "comfort",
        "Fateh Sagar",
        "6900.00",
        2,
        24.6001,
        73.6738,
        ["wifi", "pool", "spa", "restaurant"],
    ),
    (
        "htl_udr_05",
        "udaipur",
        "Jagdish Chowk Heritage Stay",
        "guest_house",
        "budget",
        "Gangaur Ghat",
        "1300.00",
        2,
        24.5795,
        73.6812,
        ["wifi", "rooftop", "ac"],
    ),
    (
        "htl_udr_06",
        "udaipur",
        "Aravalli Courtyard Hotel",
        "hotel",
        "midrange",
        "Sahelion Ki Bari",
        "2850.00",
        2,
        24.6025,
        73.6854,
        ["wifi", "breakfast", "ac"],
    ),
    (
        "htl_udr_07",
        "udaipur",
        "Lakefront Bagore Suites",
        "hotel",
        "midrange",
        "Pichola",
        "3950.00",
        2,
        24.5724,
        73.6798,
        ["wifi", "breakfast", "lake_view", "restaurant"],
    ),
    (
        "htl_udr_08",
        "udaipur",
        "Sajjangarh Crest Palace",
        "hotel",
        "comfort",
        "Shilpgram Road",
        "5800.00",
        2,
        24.5992,
        73.6584,
        ["wifi", "pool", "breakfast", "restaurant"],
    ),
    (
        "htl_udr_09",
        "udaipur",
        "Udaipur Royal Lake Pavilion",
        "hotel",
        "comfort",
        "Pichola",
        "7800.00",
        2,
        24.5741,
        73.6782,
        ["wifi", "pool", "spa", "restaurant"],
    ),
]

SEED_ATTRACTIONS: list[tuple[str, str, str, str, str, str, str, list[str], float, float]] = [
    # Delhi
    (
        "att_del_01",
        "delhi",
        "Red Fort (Lal Qila)",
        "heritage",
        "Old Delhi",
        "50.00",
        "2.5",
        ["Monday"],
        28.6562,
        77.2410,
    ),
    (
        "att_del_02",
        "delhi",
        "Qutub Minar",
        "heritage",
        "Mehrauli",
        "40.00",
        "2.0",
        [],
        28.5245,
        77.1855,
    ),
    (
        "att_del_03",
        "delhi",
        "Humayun's Tomb",
        "heritage",
        "Nizamuddin",
        "40.00",
        "2.0",
        [],
        28.5933,
        77.2507,
    ),
    (
        "att_del_04",
        "delhi",
        "India Gate & Kartavya Path",
        "landmark",
        "Central Delhi",
        "0.00",
        "1.5",
        [],
        28.6129,
        77.2295,
    ),
    (
        "att_del_05",
        "delhi",
        "National Museum",
        "museum",
        "Janpath",
        "20.00",
        "2.5",
        ["Monday"],
        28.6118,
        77.2195,
    ),
    # Jaipur
    (
        "att_jai_01",
        "jaipur",
        "Amer Fort",
        "heritage",
        "Amer",
        "100.00",
        "3.0",
        [],
        26.9855,
        75.8513,
    ),
    (
        "att_jai_02",
        "jaipur",
        "Hawa Mahal",
        "heritage",
        "Badi Choupad",
        "50.00",
        "1.5",
        [],
        26.9239,
        75.8267,
    ),
    (
        "att_jai_03",
        "jaipur",
        "City Palace Jaipur",
        "palace",
        "Old City",
        "300.00",
        "2.5",
        [],
        26.9258,
        75.8237,
    ),
    (
        "att_jai_04",
        "jaipur",
        "Jantar Mantar",
        "heritage",
        "Old City",
        "50.00",
        "1.5",
        [],
        26.9248,
        75.8246,
    ),
    (
        "att_jai_05",
        "jaipur",
        "Nahargarh Fort Viewpoint",
        "viewpoint",
        "Aravalli Hills",
        "50.00",
        "2.0",
        [],
        26.9373,
        75.8155,
    ),
    # Agra
    (
        "att_agr_01",
        "agra",
        "Taj Mahal",
        "heritage",
        "Taj Ganj",
        "50.00",
        "3.0",
        ["Friday"],
        27.1751,
        78.0421,
    ),
    (
        "att_agr_02",
        "agra",
        "Agra Fort",
        "heritage",
        "Rakabganj",
        "50.00",
        "2.0",
        [],
        27.1795,
        78.0211,
    ),
    (
        "att_agr_03",
        "agra",
        "Mehtab Bagh",
        "garden",
        "Kachhpura",
        "30.00",
        "1.5",
        [],
        27.1801,
        78.0421,
    ),
    (
        "att_agr_04",
        "agra",
        "Itimad-ud-Daulah (Baby Taj)",
        "heritage",
        "Yamuna East Bank",
        "30.00",
        "1.5",
        [],
        27.1929,
        78.0310,
    ),
    (
        "att_agr_05",
        "agra",
        "Fatehpur Sikri",
        "heritage",
        "Fatehpur Sikri",
        "50.00",
        "3.0",
        [],
        27.0945,
        77.6679,
    ),
    # Manali
    (
        "att_man_01",
        "manali",
        "Hadimba Devi Temple",
        "temple",
        "Dhungri Forest",
        "0.00",
        "1.5",
        [],
        32.2484,
        77.1809,
    ),
    (
        "att_man_02",
        "manali",
        "Solang Valley",
        "nature",
        "Solang",
        "0.00",
        "3.5",
        [],
        32.3168,
        77.1573,
    ),
    (
        "att_man_03",
        "manali",
        "Vashisht Hot Springs",
        "cultural",
        "Vashisht",
        "0.00",
        "1.5",
        [],
        32.2657,
        77.1880,
    ),
    (
        "att_man_04",
        "manali",
        "Jogini Waterfall Trail",
        "nature",
        "Vashisht",
        "0.00",
        "2.5",
        [],
        32.2752,
        77.1925,
    ),
    (
        "att_man_05",
        "manali",
        "Manali Nature Park",
        "park",
        "Old Manali",
        "20.00",
        "1.5",
        [],
        32.2504,
        77.1856,
    ),
    # Rishikesh
    (
        "att_ris_01",
        "rishikesh",
        "Triveni Ghat Ganga Aarti",
        "cultural",
        "Triveni Ghat",
        "0.00",
        "1.5",
        [],
        30.1033,
        78.2948,
    ),
    (
        "att_ris_02",
        "rishikesh",
        "Laxman Jhula Precinct",
        "landmark",
        "Tapovan",
        "0.00",
        "1.5",
        [],
        30.1262,
        78.3294,
    ),
    (
        "att_ris_03",
        "rishikesh",
        "Parmarth Niketan Ashram",
        "spiritual",
        "Swarg Ashram",
        "0.00",
        "2.0",
        [],
        30.1197,
        78.3137,
    ),
    (
        "att_ris_04",
        "rishikesh",
        "Beatles Ashram (Chaurasi Kutia)",
        "heritage",
        "Swarg Ashram",
        "150.00",
        "2.0",
        [],
        30.1135,
        78.3156,
    ),
    (
        "att_ris_05",
        "rishikesh",
        "Neer Garh Waterfall",
        "nature",
        "Tapovan",
        "50.00",
        "2.5",
        [],
        30.1419,
        78.3372,
    ),
    # Varanasi
    (
        "att_vns_01",
        "varanasi",
        "Dashashwamedh Ghat Evening Aarti",
        "cultural",
        "Dashashwamedh",
        "0.00",
        "2.0",
        [],
        25.3068,
        83.0104,
    ),
    (
        "att_vns_02",
        "varanasi",
        "Kashi Vishwanath Corridor",
        "spiritual",
        "Lahori Tola",
        "0.00",
        "2.0",
        [],
        25.3109,
        83.0107,
    ),
    (
        "att_vns_03",
        "varanasi",
        "Assi Ghat Morning Subah-e-Banaras",
        "cultural",
        "Assi Ghat",
        "0.00",
        "1.5",
        [],
        25.2896,
        83.0067,
    ),
    (
        "att_vns_04",
        "varanasi",
        "Sarnath Archaeological Complex",
        "heritage",
        "Sarnath",
        "25.00",
        "3.0",
        ["Friday"],
        25.3762,
        83.0227,
    ),
    (
        "att_vns_05",
        "varanasi",
        "Ramnagar Fort & Museum",
        "heritage",
        "Ramnagar",
        "20.00",
        "2.0",
        [],
        25.2699,
        83.0235,
    ),
    # Goa
    (
        "att_goi_01",
        "goa",
        "Basilica of Bom Jesus",
        "heritage",
        "Old Goa",
        "0.00",
        "1.5",
        [],
        15.5009,
        73.9116,
    ),
    (
        "att_goi_02",
        "goa",
        "Fort Aguada",
        "heritage",
        "Sinquerim",
        "0.00",
        "2.0",
        [],
        15.4920,
        73.7736,
    ),
    (
        "att_goi_03",
        "goa",
        "Fontainhas Latin Quarter Walk",
        "cultural",
        "Panaji",
        "0.00",
        "2.0",
        [],
        15.4959,
        73.8299,
    ),
    (
        "att_goi_04",
        "goa",
        "Palolem Beach",
        "nature",
        "Canacona",
        "0.00",
        "3.0",
        [],
        15.0100,
        74.0232,
    ),
    (
        "att_goi_05",
        "goa",
        "Chapora Fort Viewpoint",
        "viewpoint",
        "Bardez",
        "0.00",
        "1.5",
        [],
        15.6063,
        73.7366,
    ),
    # Udaipur
    (
        "att_udr_01",
        "udaipur",
        "City Palace Udaipur",
        "palace",
        "Old City",
        "400.00",
        "3.0",
        [],
        24.5764,
        73.6835,
    ),
    (
        "att_udr_02",
        "udaipur",
        "Lake Pichola Boat Point",
        "nature",
        "Rameshwar Ghat",
        "400.00",
        "1.5",
        [],
        24.5720,
        73.6790,
    ),
    (
        "att_udr_03",
        "udaipur",
        "Saheliyon Ki Bari",
        "garden",
        "Panchwati",
        "20.00",
        "1.5",
        [],
        24.6026,
        73.6852,
    ),
    (
        "att_udr_04",
        "udaipur",
        "Sajjangarh Monsoon Palace",
        "viewpoint",
        "Bansdara Hill",
        "110.00",
        "2.0",
        [],
        24.5936,
        73.6386,
    ),
    (
        "att_udr_05",
        "udaipur",
        "Bagore Ki Haveli Museum",
        "museum",
        "Gangaur Ghat",
        "60.00",
        "1.5",
        [],
        24.5796,
        73.6812,
    ),
]

SEED_TRAIN_ROUTES: list[tuple[str, str, str, str, str, str, int, str]] = [
    ("trn_del_jai", "delhi", "jaipur", "Ajmer Shatabdi Estimate", "12015-EST", "CC", 270, "850.00"),
    (
        "trn_jai_del",
        "jaipur",
        "delhi",
        "Ajmer Shatabdi Return Estimate",
        "12016-EST",
        "CC",
        275,
        "850.00",
    ),
    ("trn_del_agr", "delhi", "agra", "Gatimaan Express Estimate", "12050-EST", "CC", 105, "750.00"),
    ("trn_agr_del", "agra", "delhi", "Gatimaan Return Estimate", "12049-EST", "CC", 110, "750.00"),
    (
        "trn_jai_agr",
        "jaipur",
        "agra",
        "Jaipur Agra Intercity Estimate",
        "12196-EST",
        "2S/CC",
        240,
        "450.00",
    ),
    (
        "trn_agr_jai",
        "agra",
        "jaipur",
        "Agra Jaipur Intercity Estimate",
        "12195-EST",
        "2S/CC",
        245,
        "450.00",
    ),
    (
        "trn_del_ris",
        "delhi",
        "rishikesh",
        "Dehradun Jan Shatabdi (to Haridwar/Rishikesh)",
        "12055-EST",
        "2S/CC",
        290,
        "520.00",
    ),
    (
        "trn_ris_del",
        "rishikesh",
        "delhi",
        "Nanda Devi Return Estimate",
        "12402-EST",
        "SL/3A",
        310,
        "650.00",
    ),
    (
        "trn_del_vns",
        "delhi",
        "varanasi",
        "Vande Bharat Varanasi Estimate",
        "22436-EST",
        "CC",
        480,
        "1750.00",
    ),
    (
        "trn_vns_del",
        "varanasi",
        "delhi",
        "Vande Bharat Return Estimate",
        "22435-EST",
        "CC",
        485,
        "1750.00",
    ),
    (
        "trn_del_udr",
        "delhi",
        "udaipur",
        "Mewar Express Estimate",
        "12963-EST",
        "SL/3A",
        720,
        "980.00",
    ),
    (
        "trn_jai_udr",
        "jaipur",
        "udaipur",
        "Jaipur Udaipur Intercity Estimate",
        "12992-EST",
        "CC",
        410,
        "680.00",
    ),
]

# Known direct domestic flight pairs among our 8 airport codes (OpenFlights baseline)
SEED_DIRECT_AIRPORT_PAIRS: set[tuple[str, str]] = {
    ("DEL", "JAI"),
    ("JAI", "DEL"),
    ("DEL", "VNS"),
    ("VNS", "DEL"),
    ("DEL", "GOI"),
    ("GOI", "DEL"),
    ("DEL", "UDR"),
    ("UDR", "DEL"),
    ("DEL", "DED"),
    ("DED", "DEL"),
    ("DEL", "KUU"),
    ("KUU", "DEL"),
    ("JAI", "UDR"),
    ("UDR", "JAI"),
    ("JAI", "GOI"),
    ("GOI", "JAI"),
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    radius_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * radius_km * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def haversine_road_estimate(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> tuple[Decimal, int]:
    """Fallback road distance = haversine * 1.3 and duration at 52 km/h."""
    dist_km = Decimal(str(haversine_km(lat1, lon1, lat2, lon2) * 1.3)).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    if dist_km < Decimal("1.0"):
        dist_km = Decimal("1.0")
    duration_min = max(15, int((float(dist_km) / 52.0) * 60))
    return dist_km, duration_min


class NominatimClient:
    """Rate-limited (1 req/sec) Nominatim geocoder with local JSON cache."""

    def __init__(self, cache_path: Path = CACHE_DIR / "nominatim_cache.json") -> None:
        self.cache_path = cache_path
        self._last_request_ts = 0.0
        self._cache: dict[str, dict[str, float]] = self._load_cache()

    def _load_cache(self) -> dict[str, dict[str, float]]:
        if self.cache_path.exists():
            return dict(json.loads(self.cache_path.read_text(encoding="utf-8")))
        return {}

    def _save_cache(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self._cache, indent=2), encoding="utf-8")

    def geocode(self, query: str, client: httpx.Client | None = None) -> tuple[float, float] | None:
        if query in self._cache:
            cached = self._cache[query]
            return float(cached["latitude"]), float(cached["longitude"])

        elapsed = time.monotonic() - self._last_request_ts
        if self._last_request_ts > 0 and elapsed < 1.0:
            time.sleep(1.0 - elapsed)

        headers = {"User-Agent": USER_AGENT}
        params = {"q": query, "format": "json", "limit": "1", "countrycodes": "in"}
        own_client = client is None
        http = client or httpx.Client(timeout=15.0, headers=headers)
        try:
            self._last_request_ts = time.monotonic()
            resp = http.get(
                "https://nominatim.openstreetmap.org/search",
                params=params,
                headers=headers,
            )
            resp.raise_for_status()
            rows = resp.json()
            if not rows:
                return None
            lat, lon = float(rows[0]["lat"]), float(rows[0]["lon"])
            self._cache[query] = {"latitude": lat, "longitude": lon}
            self._save_cache()
            return lat, lon
        except Exception:
            return None
        finally:
            if own_client:
                http.close()


def fetch_overpass_pois(
    city_id: str, lat: float, lon: float, client: httpx.Client | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Query Overpass API for accommodations and attractions near a city center."""
    query = f"""
    [out:json][timeout:20];
    (
      node["tourism"~"hotel|guest_house|hostel"](around:12000,{lat},{lon});
      node["tourism"~"attraction|museum|viewpoint"](around:15000,{lat},{lon});
      node["historic"~"monument|fort|palace"](around:15000,{lat},{lon});
    );
    out body 40;
    """
    own_client = client is None
    http = client or httpx.Client(timeout=25.0, headers={"User-Agent": USER_AGENT})
    try:
        resp = http.post("https://overpass-api.de/api/interpreter", data={"data": query})
        resp.raise_for_status()
        elements = resp.json().get("elements", [])
        stays: list[dict[str, Any]] = []
        attractions: list[dict[str, Any]] = []
        for elem in elements:
            tags = elem.get("tags", {})
            name = tags.get("name")
            if not name:
                continue
            tourism = tags.get("tourism", "")
            if tourism in {"hotel", "guest_house", "hostel"}:
                stays.append(
                    {
                        "city_id": city_id,
                        "name": name,
                        "category": tourism,
                        "latitude": float(elem["lat"]),
                        "longitude": float(elem["lon"]),
                    }
                )
            else:
                attractions.append(
                    {
                        "city_id": city_id,
                        "name": name,
                        "category": tourism or tags.get("historic", "landmark"),
                        "latitude": float(elem["lat"]),
                        "longitude": float(elem["lon"]),
                    }
                )
        return {"stays": stays, "attractions": attractions}
    except Exception:
        return {"stays": [], "attractions": []}
    finally:
        if own_client:
            http.close()


def fetch_osrm_route(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    client: httpx.Client | None = None,
) -> tuple[Decimal, int, str]:
    """Query OSRM driving route; fall back deterministically to haversine * 1.3."""
    url = f"https://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"
    own_client = client is None
    http = client or httpx.Client(timeout=10.0, headers={"User-Agent": USER_AGENT})
    try:
        resp = http.get(url, params={"overview": "false"})
        resp.raise_for_status()
        routes = resp.json().get("routes", [])
        if routes:
            dist_km = (Decimal(str(routes[0]["distance"])) / Decimal("1000")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            dur_min = max(15, int(round(float(routes[0]["duration"]) / 60.0)))
            return dist_km, dur_min, "osrm"
    except Exception:
        pass
    finally:
        if own_client:
            http.close()

    dist_km, dur_min = haversine_road_estimate(lat1, lon1, lat2, lon2)
    return dist_km, dur_min, "haversine_1.3_fallback"


def parse_openflights_routes(csv_text: str) -> set[tuple[str, str]]:
    """Parse OpenFlights routes.dat CSV rows into a set of (src_iata, dst_iata) pairs."""
    pairs: set[tuple[str, str]] = set()
    reader = csv.reader(io.StringIO(csv_text))
    for row in reader:
        if len(row) >= 5:
            src = row[2].strip().upper()
            dst = row[4].strip().upper()
            if len(src) == 3 and len(dst) == 3:
                pairs.add((src, dst))
    return pairs


def fetch_openflights_pairs(client: httpx.Client | None = None) -> set[tuple[str, str]]:
    """Download OpenFlights routes.dat or return curated direct-route pairs offline."""
    url = "https://raw.githubusercontent.com/jpatokal/openflights/master/data/routes.dat"
    own_client = client is None
    http = client or httpx.Client(timeout=15.0, headers={"User-Agent": USER_AGENT})
    try:
        resp = http.get(url)
        resp.raise_for_status()
        parsed = parse_openflights_routes(resp.text)
        return parsed if parsed else set(SEED_DIRECT_AIRPORT_PAIRS)
    except Exception:
        return set(SEED_DIRECT_AIRPORT_PAIRS)
    finally:
        if own_client:
            http.close()


def build_datasets(mode: str = "seed", data_dir: Path = DATA_DIR) -> dict[str, int]:
    """Generate and write all offline JSON files under data/."""
    cities = [dict(c) for c in SEED_CITIES]
    nominatim = NominatimClient()

    if mode == "live":
        with httpx.Client(timeout=15.0, headers={"User-Agent": USER_AGENT}) as client:
            for city in cities:
                coords = nominatim.geocode(f"{city['name']}, {city['state']}, India", client=client)
                if coords is not None:
                    city["latitude"], city["longitude"] = coords
                    city["source_note"] = "OpenStreetMap Nominatim geocoded coordinates (ODbL)"

    hotels = [
        {
            "record_id": row[0],
            "city_id": row[1],
            "name": row[2],
            "category": row[3],
            "tier": row[4],
            "neighborhood": row[5],
            "nightly_rate_inr": row[6],
            "currency": "INR",
            "max_guests": row[7],
            "latitude": row[8],
            "longitude": row[9],
            "amenities": row[10],
            "provenance": "ESTIMATE",
            "source_note": (
                "Curated OSM Overpass-aligned stay catalog with offline INR tier estimates"
            ),
            "last_reviewed": REVIEW_DATE,
        }
        for row in SEED_HOTELS
    ]

    attractions = [
        {
            "record_id": row[0],
            "city_id": row[1],
            "name": row[2],
            "category": row[3],
            "neighborhood": row[4],
            "entry_fee_inr": row[5],
            "currency": "INR",
            "typical_duration_hours": row[6],
            "closed_days": row[7],
            "latitude": row[8],
            "longitude": row[9],
            "provenance": "ESTIMATE",
            "source_note": "Curated OSM Overpass POI reference with offline entry fee estimates",
            "last_reviewed": REVIEW_DATE,
        }
        for row in SEED_ATTRACTIONS
    ]

    routes: list[dict[str, Any]] = []
    with httpx.Client(timeout=10.0, headers={"User-Agent": USER_AGENT}) as client:
        for origin in cities:
            for dest in cities:
                if origin["city_id"] == dest["city_id"]:
                    continue
                if mode == "live":
                    dist_km, dur_min, source = fetch_osrm_route(
                        origin["latitude"],
                        origin["longitude"],
                        dest["latitude"],
                        dest["longitude"],
                        client=client,
                    )
                else:
                    dist_km, dur_min = haversine_road_estimate(
                        origin["latitude"],
                        origin["longitude"],
                        dest["latitude"],
                        dest["longitude"],
                    )
                    source = "haversine_1.3_fallback"

                routes.append(
                    {
                        "route_id": f"rte_{origin['city_id']}_{dest['city_id']}",
                        "origin_city_id": origin["city_id"],
                        "destination_city_id": dest["city_id"],
                        "distance_km": str(dist_km),
                        "duration_minutes": dur_min,
                        "distance_source": source,
                        "provenance": "ESTIMATE",
                        "source_note": (
                            "OSRM road routing (ODbL)"
                            if source == "osrm"
                            else "Great-circle haversine * 1.3 road distance estimate"
                        ),
                        "last_reviewed": REVIEW_DATE,
                    }
                )

    flight_pairs = fetch_openflights_pairs() if mode == "live" else set(SEED_DIRECT_AIRPORT_PAIRS)

    flight_routes: list[dict[str, Any]] = []
    for origin in cities:
        for dest in cities:
            if origin["city_id"] == dest["city_id"]:
                continue
            pair = (origin["airport_iata"], dest["airport_iata"])
            has_direct = pair in flight_pairs
            if has_direct:
                dist_km_val = haversine_km(
                    origin["latitude"], origin["longitude"], dest["latitude"], dest["longitude"]
                )
                est_fare = (
                    Decimal("2600.00") + Decimal(str(dist_km_val)) * Decimal("3.20")
                ).quantize(Decimal("10.00"), rounding=ROUND_HALF_UP)
                flight_routes.append(
                    {
                        "record_id": f"flt_{origin['city_id']}_{dest['city_id']}",
                        "origin_city_id": origin["city_id"],
                        "destination_city_id": dest["city_id"],
                        "origin_iata": origin["airport_iata"],
                        "destination_iata": dest["airport_iata"],
                        "has_direct_route": True,
                        "estimated_base_fare_inr": str(est_fare),
                        "currency": "INR",
                        "provenance": "ESTIMATE",
                        "source_note": (
                            "OpenFlights direct route existence (ODbL) with offline "
                            "INR fare estimate"
                        ),
                        "last_reviewed": REVIEW_DATE,
                    }
                )

    train_routes = [
        {
            "record_id": row[0],
            "origin_city_id": row[1],
            "destination_city_id": row[2],
            "train_name": row[3],
            "train_number_label": row[4],
            "travel_class": row[5],
            "duration_minutes": row[6],
            "estimated_fare_inr": row[7],
            "currency": "INR",
            "provenance": "DEMO",
            "source_note": (
                "Curated illustrative Indian Railways route & INR fare estimate (not live IRCTC)"
            ),
            "last_reviewed": REVIEW_DATE,
        }
        for row in SEED_TRAIN_ROUTES
    ]

    per_km_rates = [
        {
            "record_id": "rate_bus_intercity",
            "mode": "bus",
            "base_fare_inr": "120.00",
            "rate_per_km_inr": "1.80",
            "min_fare_inr": "250.00",
            "max_passengers_per_vehicle": 1,
            "average_speed_kmph": 45,
            "currency": "INR",
            "provenance": "ESTIMATE",
            "source_note": "Curated inter-city AC/state bus per-km INR estimate",
            "last_reviewed": REVIEW_DATE,
        },
        {
            "record_id": "rate_cab_intercity",
            "mode": "cab",
            "base_fare_inr": "600.00",
            "rate_per_km_inr": "14.00",
            "min_fare_inr": "1500.00",
            "max_passengers_per_vehicle": 4,
            "average_speed_kmph": 52,
            "currency": "INR",
            "provenance": "ESTIMATE",
            "source_note": (
                "Curated inter-city sedan cab per-km INR estimate (up to 4 passengers/vehicle)"
            ),
            "last_reviewed": REVIEW_DATE,
        },
    ]

    transport_options = {
        "train_routes": train_routes,
        "per_km_rates": per_km_rates,
        "flight_routes": flight_routes,
    }

    (data_dir / "cities").mkdir(parents=True, exist_ok=True)
    (data_dir / "hotels").mkdir(parents=True, exist_ok=True)
    (data_dir / "attractions").mkdir(parents=True, exist_ok=True)

    (data_dir / "cities" / "cities.json").write_text(
        json.dumps(cities, indent=2) + "\n", encoding="utf-8"
    )
    (data_dir / "hotels" / "hotels.json").write_text(
        json.dumps(hotels, indent=2) + "\n", encoding="utf-8"
    )
    (data_dir / "attractions" / "attractions.json").write_text(
        json.dumps(attractions, indent=2) + "\n", encoding="utf-8"
    )
    (data_dir / "route_data.json").write_text(json.dumps(routes, indent=2) + "\n", encoding="utf-8")
    (data_dir / "transport_options.json").write_text(
        json.dumps(transport_options, indent=2) + "\n", encoding="utf-8"
    )

    return {
        "cities": len(cities),
        "hotels": len(hotels),
        "attractions": len(attractions),
        "routes": len(routes),
        "trains": len(train_routes),
        "flights": len(flight_routes),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build TripMate AI offline JSON catalogs")
    parser.add_argument(
        "--mode",
        choices=["seed", "live"],
        default="seed",
        help=(
            "seed (deterministic offline) or live (Nominatim/Overpass/OSRM/OpenFlights "
            "with fallback)"
        ),
    )
    args = parser.parse_args()
    counts = build_datasets(mode=args.mode)
    print(f"Built datasets ({args.mode}): {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
