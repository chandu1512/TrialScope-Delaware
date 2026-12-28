"""Offline geocoding and Haversine distance utilities for DE/MD/PA/NJ corridor."""

from __future__ import annotations

import math
from typing import Optional, Tuple

# Coordinates (lat, lon) for Delaware cities/ZIP centroids and major corridor cities.
DE_ZIP_COORDS: dict[str, Tuple[float, float]] = {
    # New Castle County
    "19701": (39.619, -75.724),  # Bear
    "19702": (39.634, -75.694),  # Newark
    "19703": (39.805, -75.462),  # Claymont
    "19706": (39.575, -75.657),  # Delaware City
    "19707": (39.786, -75.695),  # Hockessin
    "19709": (39.449, -75.716),  # Middletown
    "19711": (39.698, -75.754),  # Newark
    "19713": (39.674, -75.733),  # Newark (Christiana/UD)
    "19716": (39.678, -75.751),  # UD Newark campus
    "19717": (39.678, -75.751),
    "19720": (39.662, -75.566),  # New Castle
    "19734": (39.392, -75.689),  # Townsend
    "19801": (39.740, -75.548),  # Wilmington
    "19802": (39.766, -75.545),  # Wilmington
    "19803": (39.800, -75.544),  # Wilmington (Nemours/AI duPont)
    "19804": (39.734, -75.603),  # Wilmington
    "19805": (39.746, -75.581),  # Wilmington
    "19806": (39.758, -75.572),  # Wilmington
    "19807": (39.783, -75.603),  # Wilmington / Greenville
    "19808": (39.740, -75.655),  # Wilmington / Pike Creek
    "19809": (39.776, -75.498),  # Wilmington
    "19810": (39.818, -75.505),  # Wilmington
    "19718": (39.687, -75.676),  # Christiana Hospital / Helen F. Graham
    # Kent County
    "19901": (39.158, -75.524),  # Dover
    "19904": (39.164, -75.568),  # Dover
    "19934": (39.110, -75.562),  # Camden
    "19938": (39.217, -75.663),  # Clayton
    "19943": (39.007, -75.577),  # Felton
    "19946": (39.012, -75.479),  # Frederica
    "19952": (38.924, -75.576),  # Harrington
    "19962": (39.035, -75.501),  # Magnolia
    "19977": (39.299, -75.605),  # Smyrna
    # Sussex County
    "19930": (38.539, -75.055),  # Bethany Beach
    "19933": (38.756, -75.604),  # Bridgeville
    "19940": (38.458, -75.570),  # Delmar
    "19947": (38.690, -75.385),  # Georgetown
    "19956": (38.556, -75.571),  # Laurel
    "19958": (38.774, -75.139),  # Lewes (Beebe)
    "19963": (38.912, -75.428),  # Milford (Bayhealth Sussex)
    "19966": (38.591, -75.291),  # Millsboro
    "19968": (38.777, -75.310),  # Milton
    "19970": (38.526, -75.087),  # Ocean View
    "19971": (38.716, -75.083),  # Rehoboth Beach (Beebe Health Campus)
    "19973": (38.641, -75.611),  # Seaford (TidalHealth Nanticoke)
    "19975": (38.457, -75.058),  # Selbyville
}

CITY_COORDS: dict[str, Tuple[float, float]] = {
    # Delaware
    "newark, de": (39.6837, -75.7497),
    "wilmington, de": (39.7447, -75.5484),
    "christiana, de": (39.6662, -75.6633),
    "dover, de": (39.1582, -75.5244),
    "middletown, de": (39.4496, -75.7163),
    "smyrna, de": (39.2998, -75.6046),
    "milford, de": (38.9126, -75.4280),
    "lewes, de": (38.7746, -75.1393),
    "rehoboth beach, de": (38.7209, -75.0760),
    "georgetown, de": (38.6901, -75.3855),
    "seaford, de": (38.6412, -75.6110),
    "millsboro, de": (38.5915, -75.2913),
    "new castle, de": (39.6621, -75.5663),
    "bear, de": (39.6293, -75.6583),
    "hockessin, de": (39.7868, -75.6966),
    "claymont, de": (39.8004, -75.4594),
    "ocean view, de": (38.5454, -75.0891),
    "millville, de": (38.5529, -75.1257),
    "laurel, de": (38.5565, -75.5713),
    "camden, de": (39.1134, -75.5419),
    # Pennsylvania
    "philadelphia, pa": (39.9526, -75.1652),
    "chester, pa": (39.8496, -75.3557),
    "wynnewood, pa": (40.0040, -75.2760),
    "abington, pa": (40.1190, -75.1205),
    "bryn mawr, pa": (40.0218, -75.3163),
    "west chester, pa": (39.9607, -75.6055),
    "radnor, pa": (40.0462, -75.3599),
    "king of prussia, pa": (40.0893, -75.3960),
    "paoli, pa": (40.0426, -75.4835),
    "pittsburgh, pa": (40.4406, -79.9959),
    "hershey, pa": (40.2859, -76.6502),
    "allentown, pa": (40.6084, -75.4902),
    "lancaster, pa": (40.0379, -76.3055),
    "bethlehem, pa": (40.6259, -75.3705),
    "reading, pa": (40.3356, -75.9269),
    "york, pa": (39.9626, -76.7277),
    "harrisburg, pa": (40.2732, -76.8867),
    "danville, pa": (40.9634, -76.6127),
    "scranton, pa": (41.4090, -75.6624),
    "erie, pa": (42.1292, -80.0851),
    "state college, pa": (40.7934, -77.8600),
    "norristown, pa": (40.1215, -75.3399),
    "doylestown, pa": (40.3101, -75.1299),
    "media, pa": (39.9168, -75.3877),
    "upland, pa": (39.8532, -75.3832),
    "darby, pa": (39.9184, -75.2591),
    "glen mills, pa": (39.8837, -75.4902),
    "kennett square, pa": (39.8468, -75.7116),
    "exton, pa": (40.0290, -75.6213),
    "coatesville, pa": (39.9832, -75.8238),
    "collegeville, pa": (40.1859, -75.4516),
    "lansdale, pa": (40.2415, -75.2838),
    "easton, pa": (40.6884, -75.2207),
    "williamsport, pa": (41.2412, -77.0011),
    # Maryland
    "baltimore, md": (39.2904, -76.6122),
    "bethesda, md": (38.9847, -77.0947),
    "rockville, md": (39.0840, -77.1528),
    "silver spring, md": (38.9907, -77.0261),
    "annapolis, md": (38.9784, -76.4922),
    "salisbury, md": (38.3607, -75.5994),
    "easton, md": (38.7743, -76.0763),
    "elkton, md": (39.6068, -75.8333),
    "bel air, md": (39.5359, -76.3483),
    "towson, md": (39.4015, -76.6019),
    "columbia, md": (39.2037, -76.8610),
    "frederick, md": (39.4143, -77.4105),
    "gaithersburg, md": (39.1434, -77.2014),
    "germantown, md": (39.1732, -77.2717),
    "hagerstown, md": (39.6418, -77.7200),
    "berlin, md": (38.3226, -75.2177),
    "havre de grace, md": (39.5493, -76.0916),
    "glenn dale, md": (38.9854, -76.8097),
    "greenbelt, md": (39.0046, -76.8755),
    "lutherville, md": (39.4279, -76.6211),
    "timonium, md": (39.4373, -76.6197),
    "white marsh, md": (39.3734, -76.4636),
    "cumberland, md": (39.6529, -78.7625),
    # New Jersey
    "camden, nj": (39.9259, -75.1196),
    "new brunswick, nj": (40.4862, -74.4518),
    "hackensack, nj": (40.8859, -74.0435),
    "morristown, nj": (40.7968, -74.4815),
    "newark, nj": (40.7357, -74.1724),
    "cherry hill, nj": (39.9348, -74.9912),
    "princeton, nj": (40.3573, -74.6672),
    "trenton, nj": (40.2206, -74.7597),
    "marlton, nj": (39.8912, -74.9218),
    "voorhees, nj": (39.8473, -74.9510),
    "mount holly, nj": (39.9929, -74.7879),
    "vineland, nj": (39.4862, -75.0257),
    "egg harbor township, nj": (39.4090, -74.6435),
    "cape may court house, nj": (39.0826, -74.8238),
    "atlantic city, nj": (39.3643, -74.4229),
    "somers point, nj": (39.3176, -74.5957),
    "galloway, nj": (39.4829, -74.5138),
    "toms river, nj": (39.9537, -74.1979),
    "livingston, nj": (40.7959, -74.3149),
    "basking ridge, nj": (40.7062, -74.5493),
    "ridgewood, nj": (40.9793, -74.1165),
    "edison, nj": (40.5187, -74.4121),
    "plainfield, nj": (40.6337, -74.4074),
    "summit, nj": (40.7156, -74.3646),
    "neptune, nj": (40.2143, -74.0274),
    "long branch, nj": (40.3043, -73.9924),
    "teaneck, nj": (40.8976, -74.0160),
    "paramus, nj": (40.9445, -74.0754),
    "jersey city, nj": (40.7178, -74.0431),
    "paterson, nj": (40.9168, -74.1718),
    "elizabeth, nj": (40.6640, -74.2107),
    "red bank, nj": (40.3471, -74.0643),
    "freehold, nj": (40.2601, -74.2738),
    "flemington, nj": (40.5123, -74.8593),
    "brick, nj": (40.0579, -74.1371),
    "hamilton, nj": (40.2280, -74.6610),
    "sewell, nj": (39.7662, -75.1449),
    "mullica hill, nj": (39.7393, -75.2241),
    "salem, nj": (39.5718, -75.4671),
}

STATE_ABBR = {
    "delaware": "de",
    "de": "de",
    "pennsylvania": "pa",
    "pa": "pa",
    "maryland": "md",
    "md": "md",
    "new jersey": "nj",
    "nj": "nj",
}

STATE_CENTROIDS: dict[str, Tuple[float, float]] = {
    "de": (39.1582, -75.5244),
    "pa": (40.2732, -76.8867),
    "md": (39.2904, -76.6122),
    "nj": (40.2206, -74.7597),
}


def resolve_coords(
    zip_code: str = "", city: str = "", state: str = ""
) -> Optional[Tuple[float, float]]:
    """Resolve lat/lon from ZIP code or city/state without external API calls."""
    z = (zip_code or "").strip()[:5]
    if z in DE_ZIP_COORDS:
        return DE_ZIP_COORDS[z]
    # ZIP prefix approximations for corridor states
    if len(z) == 5 and z.isdigit():
        if z.startswith(("197", "198")):
            return (39.71, -75.60)
        if z.startswith("199"):
            return (38.90, -75.42)
        if z.startswith(("190", "191")):
            return (39.95, -75.17)
        if z.startswith(("193", "194")):
            return (40.04, -75.45)
        if z.startswith("212"):
            return (39.29, -76.61)
        if z.startswith(("208", "209")):
            return (39.04, -77.12)
        if z.startswith("218"):
            return (38.36, -75.55)
        if z.startswith("081"):
            return (39.92, -75.05)
        if z.startswith("080"):
            return (39.85, -74.95)
        if z.startswith("085"):
            return (40.30, -74.66)
        if z.startswith("089"):
            return (40.49, -74.45)

    st = STATE_ABBR.get((state or "").strip().lower(), "")
    c = (city or "").strip().lower()
    if c and st:
        key = f"{c}, {st}"
        if key in CITY_COORDS:
            return CITY_COORDS[key]
    if st in STATE_CENTROIDS:
        return STATE_CENTROIDS[st]
    return None


def classify_de_county(city: str = "", zip_code: str = "") -> Optional[str]:
    """Classify a Delaware site into New Castle, Kent, or Sussex county."""
    z = (zip_code or "").strip()[:5]
    if z.startswith(("197", "198")):
        return "New Castle"
    if z in {"19901", "19902", "19903", "19904", "19934", "19936", "19938", "19943", "19946", "19952", "19953", "19954", "19955", "19961", "19962", "19964", "19977", "19979", "19980"}:
        return "Kent"
    if z.startswith("199"):
        return "Sussex"
    c = (city or "").strip().lower()
    if c in {"wilmington", "newark", "christiana", "new castle", "bear", "hockessin", "claymont", "middletown", "townsend", "pike creek", "greenville", "elsmere"}:
        return "New Castle"
    if c in {"dover", "smyrna", "camden", "milford", "clayton", "harrington", "felton", "frederica", "magnolia", "wyoming"}:
        return "Kent"
    if c in {"lewes", "rehoboth beach", "georgetown", "seaford", "millsboro", "milton", "laurel", "bethany beach", "ocean view", "bridgeville", "delmar", "selbyville", "millville"}:
        return "Sussex"
    return None


def haversine_miles(
    coord1: Tuple[float, float], coord2: Tuple[float, float]
) -> float:
    """Calculate great-circle distance in miles between two (lat, lon) pairs."""
    lat1, lon1 = math.radians(coord1[0]), math.radians(coord1[1])
    lat2, lon2 = math.radians(coord2[0]), math.radians(coord2[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 3958.8 * 2 * math.asin(math.sqrt(a))
