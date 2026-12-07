"""City lookup for the deck's idle screen (Open-Meteo, free, no API key).
The board itself downloads the forecast; the manager only turns a city name into coordinates."""
import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


class GeocodeError(Exception):
    pass


def geocode(city: str) -> dict:
    """'Bolzano' -> {'label': 'Bolzano, Italy', 'latitude': 46.49, 'longitude': 11.34}"""
    name, _, country = (s.strip() for s in city.partition(","))
    try:
        r = requests.get(GEOCODE_URL, params={"name": name, "count": 10, "language": "en"}, timeout=8)
        r.raise_for_status()
        results = r.json().get("results") or []
    except (requests.RequestException, ValueError) as e:
        raise GeocodeError(f"city lookup failed: {e}") from e
    if country:     # "Paris, US" / "Paris, Texas" narrows the choice
        c = country.lower()
        results = [x for x in results if c in (x.get("country", "") + " " + x.get("country_code", "") + " "
                                                 + x.get("admin1", "")).lower()] or results
    if not results:
        raise GeocodeError(f"city '{city}' not found")
    best = results[0]
    return {"label": f"{best['name']}, {best.get('country', best.get('country_code', ''))}".strip(", "),
            "latitude": round(best["latitude"], 4), "longitude": round(best["longitude"], 4)}
