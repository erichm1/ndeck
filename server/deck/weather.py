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


# ---------------- the forecast, for NUI.os's Weather tab (the deck downloads its own, smaller one) ----------------
import threading
import time

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
CACHE_S = 600                                   # Open-Meteo updates its models about every hour: 10 min is fresh
DAYS = 10
CURRENT = ("temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,cloud_cover,"
           "pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m,dew_point_2m,visibility,uv_index")
HOURLY = ("temperature_2m,apparent_temperature,relative_humidity_2m,precipitation_probability,precipitation,weather_code,"
          "wind_speed_10m,wind_direction_10m,wind_gusts_10m,uv_index,is_day")
DAILY = ("weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,apparent_temperature_min,sunrise,sunset,"
         "daylight_duration,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,wind_gusts_10m_max,"
         "wind_direction_10m_dominant,uv_index_max")
_cache, _lock = {}, threading.Lock()


class WeatherError(Exception):
    pass


def search(name: str) -> list:
    """Places for a name, to see the weather somewhere else: [{label, latitude, longitude}]"""
    name = (name or "").strip()[:80]
    if len(name) < 2:
        return []
    try:
        r = requests.get(GEOCODE_URL, params={"name": name, "count": 8, "language": "en"}, timeout=8)
        r.raise_for_status()
        results = r.json().get("results") or []
    except (requests.RequestException, ValueError) as e:
        raise GeocodeError(f"city lookup failed: {e}") from e
    return [{"label": ", ".join(x for x in (p.get("name"), p.get("admin1"), p.get("country")) if x),
             "latitude": round(p["latitude"], 4), "longitude": round(p["longitude"], 4)} for p in results]


def _rows(block: dict, keys: dict) -> list:
    """Open-Meteo's columns ({time: [...], temperature_2m: [...]}) as rows ([{t, temp}])"""
    times = block.get("time") or []
    return [{"t": t, **{short: (block.get(long) or [None] * len(times))[i] for short, long in keys.items()}}
            for i, t in enumerate(times)]


def forecast(lat: float, lon: float, fahrenheit: bool = False) -> dict:
    """Now, every hour of the next 10 days, every day, and the air: in the place's own time (unix + its offset)."""
    key = (round(lat, 3), round(lon, 3), bool(fahrenheit))
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_S:
            return hit[1]
    params = {"latitude": lat, "longitude": lon, "current": CURRENT, "hourly": HOURLY, "daily": DAILY,
              "timezone": "auto", "forecast_days": DAYS, "timeformat": "unixtime"}
    if fahrenheit:
        params.update(temperature_unit="fahrenheit", wind_speed_unit="mph", precipitation_unit="inch")
    try:
        r = requests.get(FORECAST_URL, params=params, timeout=10)
        r.raise_for_status()
        d = r.json()
    except (requests.RequestException, ValueError) as e:
        raise WeatherError(f"the forecast could not be downloaded: {e}") from e
    cur = d.get("current") or {}
    out = {
        "latitude": d.get("latitude", lat), "longitude": d.get("longitude", lon),
        "offset": d.get("utc_offset_seconds", 0), "tz": d.get("timezone", ""), "fahrenheit": bool(fahrenheit),
        "units": {"temp": "°F" if fahrenheit else "°C", "wind": "mph" if fahrenheit else "km/h",
                  "precip": "in" if fahrenheit else "mm", "pressure": "hPa"},
        "current": {"t": cur.get("time"), "temp": cur.get("temperature_2m"), "feels": cur.get("apparent_temperature"),
                    "hum": cur.get("relative_humidity_2m"), "day": cur.get("is_day"), "precip": cur.get("precipitation"),
                    "code": cur.get("weather_code"), "cloud": cur.get("cloud_cover"), "pressure": cur.get("pressure_msl"),
                    "wind": cur.get("wind_speed_10m"), "dir": cur.get("wind_direction_10m"), "gust": cur.get("wind_gusts_10m"),
                    "dew": cur.get("dew_point_2m"), "vis": cur.get("visibility"), "uv": cur.get("uv_index")},
        "hourly": _rows(d.get("hourly") or {}, {"temp": "temperature_2m", "feels": "apparent_temperature", "hum": "relative_humidity_2m",
                                                "pp": "precipitation_probability", "precip": "precipitation", "code": "weather_code",
                                                "wind": "wind_speed_10m", "dir": "wind_direction_10m", "gust": "wind_gusts_10m",
                                                "uv": "uv_index", "day": "is_day"}),
        "daily": _rows(d.get("daily") or {}, {"code": "weather_code", "hi": "temperature_2m_max", "lo": "temperature_2m_min",
                                              "feels_hi": "apparent_temperature_max", "feels_lo": "apparent_temperature_min",
                                              "sunrise": "sunrise", "sunset": "sunset", "daylight": "daylight_duration",
                                              "precip": "precipitation_sum", "pp": "precipitation_probability_max",
                                              "wind": "wind_speed_10m_max", "gust": "wind_gusts_10m_max",
                                              "dir": "wind_direction_10m_dominant", "uv": "uv_index_max"}),
        "air": _air(lat, lon),
        "at": int(time.time()),
    }
    with _lock:
        _cache[key] = (time.time(), out)
    return out


def _air(lat: float, lon: float):
    """The air now (European and US index, particles, ozone): None when it can't be had - the rest still shows."""
    try:
        r = requests.get(AIR_URL, params={"latitude": lat, "longitude": lon, "timeformat": "unixtime",
                                          "current": "european_aqi,us_aqi,pm2_5,pm10,ozone,nitrogen_dioxide"}, timeout=8)
        r.raise_for_status()
        c = r.json().get("current") or {}
    except (requests.RequestException, ValueError):
        return None
    if c.get("european_aqi") is None and c.get("us_aqi") is None:
        return None
    return {"eu": c.get("european_aqi"), "us": c.get("us_aqi"), "pm25": c.get("pm2_5"), "pm10": c.get("pm10"),
            "o3": c.get("ozone"), "no2": c.get("nitrogen_dioxide")}
