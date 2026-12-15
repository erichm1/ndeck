"""The Weather tab's forecast (deck/weather.py, /api/weather/): Open-Meteo is never called, its answers are faked."""
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from . import weather
from .models import Device, Profile

FORECAST = {
    "latitude": 48.86, "longitude": 2.35, "utc_offset_seconds": 3600, "timezone": "Europe/Paris",
    "current": {"time": 1797000000, "temperature_2m": 11.2, "apparent_temperature": 9.8, "relative_humidity_2m": 71, "is_day": 1,
                "precipitation": 0.0, "weather_code": 2, "cloud_cover": 40, "pressure_msl": 1016.2, "wind_speed_10m": 12.0,
                "wind_direction_10m": 230, "wind_gusts_10m": 25.0, "dew_point_2m": 6.1, "visibility": 24000, "uv_index": 2.5},
    "hourly": {"time": [1797000000, 1797003600], "temperature_2m": [11.2, 12.0], "apparent_temperature": [9.8, 10.5],
               "relative_humidity_2m": [71, 68], "precipitation_probability": [10, 35], "precipitation": [0, 0.2],
               "weather_code": [2, 61], "wind_speed_10m": [12, 14], "wind_direction_10m": [230, 240], "wind_gusts_10m": [25, 28],
               "uv_index": [2.5, 2.9], "is_day": [1, 1]},
    "daily": {"time": [1796972400], "weather_code": [61], "temperature_2m_max": [13.1], "temperature_2m_min": [6.4],
              "apparent_temperature_max": [12.0], "apparent_temperature_min": [4.2], "sunrise": [1796997000], "sunset": [1797031000],
              "daylight_duration": [34000], "precipitation_sum": [1.4], "precipitation_probability_max": [60],
              "wind_speed_10m_max": [18], "wind_gusts_10m_max": [35], "wind_direction_10m_dominant": [235], "uv_index_max": [3.1]},
}
AIR = {"current": {"european_aqi": 32, "us_aqi": 45, "pm2_5": 8.1, "pm10": 14.0, "ozone": 50.0, "nitrogen_dioxide": 12.0}}


def fake_get(url, params=None, timeout=None, **kw):
    r = mock.Mock()
    r.raise_for_status = mock.Mock()
    if "air-quality" in url:
        r.json.return_value = AIR
    elif "geocoding" in url:
        r.json.return_value = {"results": [{"name": "Paris", "admin1": "Île-de-France", "country": "France", "latitude": 48.85341, "longitude": 2.3488}]}
    else:
        r.json.return_value = FORECAST
    return r


class ForecastTests(TestCase):
    def setUp(self):
        weather._cache.clear()

    def test_columns_become_rows_in_the_place_s_time(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get) as get:
            w = weather.forecast(48.8566, 2.3522)
        self.assertEqual(w["offset"], 3600)
        self.assertEqual(w["units"]["temp"], "°C")
        self.assertEqual(w["current"]["temp"], 11.2)
        self.assertEqual(w["hourly"][1], {"t": 1797003600, "temp": 12.0, "feels": 10.5, "hum": 68, "pp": 35, "precip": 0.2, "code": 61,
                                          "wind": 14, "dir": 240, "gust": 28, "uv": 2.9, "day": 1})
        self.assertEqual(w["daily"][0]["hi"], 13.1)
        self.assertEqual(w["air"]["eu"], 32)
        self.assertNotIn("temperature_unit", get.call_args_list[0].kwargs["params"])

    def test_fahrenheit_asks_for_imperial_units(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get) as get:
            w = weather.forecast(48.8566, 2.3522, fahrenheit=True)
        p = get.call_args_list[0].kwargs["params"]
        self.assertEqual((p["temperature_unit"], p["wind_speed_unit"], p["precipitation_unit"]), ("fahrenheit", "mph", "inch"))
        self.assertEqual(w["units"]["wind"], "mph")

    def test_a_second_ask_within_10_minutes_is_cached(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get) as get:
            weather.forecast(48.8566, 2.3522)
            weather.forecast(48.8566, 2.3522)
        self.assertEqual(get.call_count, 2)                     # the forecast and the air, once

    def test_no_air_quality_still_gives_the_forecast(self):
        def no_air(url, **kw):
            if "air-quality" in url:
                raise requests.ConnectionError("down")
            return fake_get(url, **kw)
        with mock.patch("deck.weather.requests.get", side_effect=no_air):
            w = weather.forecast(48.8566, 2.3522)
        self.assertIsNone(w["air"])
        self.assertEqual(w["current"]["code"], 2)

    def test_a_failed_download_is_an_error(self):
        with mock.patch("deck.weather.requests.get", side_effect=requests.ConnectionError("down")):
            with self.assertRaises(weather.WeatherError):
                weather.forecast(48.8566, 2.3522)

    def test_search_lists_places(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get):
            self.assertEqual(weather.search("Paris"), [{"label": "Paris, Île-de-France, France", "latitude": 48.8534, "longitude": 2.3488}])
            self.assertEqual(weather.search("P"), [])


class WeatherApiTests(TestCase):
    def setUp(self):
        weather._cache.clear()
        self.c = APIClient()
        self.c.force_login(get_user_model().objects.create_user("ana", password="pw-12345678", is_staff=True))
        self.d = Device.objects.create(active_profile=Profile.objects.create(name="Test"), weather_city="Paris, France",
                                       latitude=48.8566, longitude=2.3522, fahrenheit=True)

    def test_the_deck_s_city_with_its_units(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get) as get:
            r = self.c.get(f"/api/weather/?device={self.d.pk}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["label"], r.data["home"]), ("Paris, France", True))
        self.assertEqual(get.call_args_list[0].kwargs["params"]["temperature_unit"], "fahrenheit")

    def test_another_place_and_units_chosen_here(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get) as get:
            r = self.c.get("/api/weather/?lat=48.85&lon=2.35&label=Paris&units=c")
        self.assertEqual((r.status_code, r.data["label"], r.data["home"]), (200, "Paris", False))
        self.assertNotIn("temperature_unit", get.call_args_list[0].kwargs["params"])

    def test_bad_places_and_no_city(self):
        self.assertEqual(self.c.get("/api/weather/?lat=99&lon=2").status_code, 400)
        self.assertEqual(self.c.get("/api/weather/?lat=x&lon=2").status_code, 400)
        self.d.latitude = self.d.longitude = None
        self.d.save()
        self.assertEqual(self.c.get(f"/api/weather/?device={self.d.pk}").status_code, 404)

    def test_open_meteo_down_is_502(self):
        with mock.patch("deck.weather.requests.get", side_effect=requests.ConnectionError("down")):
            self.assertEqual(self.c.get(f"/api/weather/?device={self.d.pk}").status_code, 502)

    def test_search(self):
        with mock.patch("deck.weather.requests.get", side_effect=fake_get):
            r = self.c.get("/api/weather/search/?q=Paris")
        self.assertEqual(r.data[0]["label"], "Paris, Île-de-France, France")
