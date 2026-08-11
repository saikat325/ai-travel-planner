"""
Weather router using Open-Meteo (free, no API key needed) + geocoding
"""

from fastapi import APIRouter, HTTPException
import httpx
from typing import Optional

router = APIRouter()

# Free geocoding API
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


async def get_coordinates(city: str, country: str = "") -> tuple:
    """Get lat/lon for a city using free Open-Meteo geocoding.
    
    Always queries with city name only — Open-Meteo geocoding does not accept
    combined "city country" strings. When country is provided we fetch more
    candidates and pick the best match by country name.
    """
    count = 5 if country else 1
    async with httpx.AsyncClient() as client:
        resp = await client.get(GEOCODING_URL, params={
            "name": city.strip(),   # city only — never concatenate country here
            "count": count,
            "language": "en",
            "format": "json"
        })
        data = resp.json()
        if not data.get("results"):
            raise HTTPException(status_code=404, detail=f"Location '{city}' not found")

        results = data["results"]

        # If caller supplied a country, prefer results whose country matches
        if country:
            country_lower = country.strip().lower()
            for r in results:
                if country_lower in (r.get("country", "") or "").lower() or                    country_lower in (r.get("country_code", "") or "").lower():
                    result = r
                    break
            else:
                result = results[0]   # fallback: first result
        else:
            result = results[0]

        return result["latitude"], result["longitude"], result.get("name", city), result.get("country", country)


@router.get("/{city}")
async def get_weather(city: str, country: str = ""):
    """Get current + 7-day forecast for a city"""
    
    lat, lon, place_name, country_name = await get_coordinates(city, country)
    
    async with httpx.AsyncClient() as client:
        resp = await client.get(WEATHER_URL, params={
            "latitude": lat,
            "longitude": lon,
            "current": [
                "temperature_2m", "relative_humidity_2m", "precipitation",
                "weather_code", "wind_speed_10m", "apparent_temperature",
                "uv_index", "surface_pressure"
            ],
            "daily": [
                "weather_code", "temperature_2m_max", "temperature_2m_min",
                "precipitation_sum", "precipitation_probability_max",
                "uv_index_max", "sunrise", "sunset", "wind_speed_10m_max"
            ],
            "hourly": ["temperature_2m", "precipitation_probability", "weather_code"],
            "timezone": "auto",
            "forecast_days": 7
        })
        weather_data = resp.json()
    
    # Parse current weather
    current = weather_data.get("current", {})
    daily = weather_data.get("daily", {})
    hourly = weather_data.get("hourly", {})
    
    def weather_code_to_desc(code: int) -> tuple:
        """Convert WMO code to description + emoji"""
        codes = {
            0: ("Clear sky", "☀️"), 1: ("Mainly clear", "🌤️"),
            2: ("Partly cloudy", "⛅"), 3: ("Overcast", "☁️"),
            45: ("Foggy", "🌫️"), 48: ("Icy fog", "🌫️"),
            51: ("Light drizzle", "🌦️"), 53: ("Drizzle", "🌦️"),
            61: ("Light rain", "🌧️"), 63: ("Rain", "🌧️"), 65: ("Heavy rain", "⛈️"),
            71: ("Light snow", "🌨️"), 73: ("Snow", "❄️"), 75: ("Heavy snow", "❄️"),
            80: ("Rain showers", "🌦️"), 81: ("Showers", "🌧️"), 82: ("Heavy showers", "⛈️"),
            95: ("Thunderstorm", "⛈️"), 99: ("Heavy thunderstorm", "⛈️")
        }
        return codes.get(code, ("Unknown", "🌡️"))
    
    desc, emoji = weather_code_to_desc(current.get("weather_code", 0))
    
    # Build 7-day forecast
    forecast = []
    days_list = daily.get("time", [])
    for i, day in enumerate(days_list):
        day_desc, day_emoji = weather_code_to_desc(daily.get("weather_code", [0]*7)[i])
        forecast.append({
            "date": day,
            "description": day_desc,
            "emoji": day_emoji,
            "temp_max": daily.get("temperature_2m_max", [None]*7)[i],
            "temp_min": daily.get("temperature_2m_min", [None]*7)[i],
            "rain_probability": daily.get("precipitation_probability_max", [0]*7)[i],
            "uv_index": daily.get("uv_index_max", [0]*7)[i],
            "sunrise": daily.get("sunrise", [""]*7)[i],
            "sunset": daily.get("sunset", [""]*7)[i],
            "wind_speed": daily.get("wind_speed_10m_max", [0]*7)[i],
        })
    
    # Build weather summary for AI
    rain_days = sum(1 for d in forecast if d["rain_probability"] > 50)
    avg_temp = sum(d["temp_max"] for d in forecast if d["temp_max"]) / max(len(forecast), 1)
    weather_summary = f"Average temp {avg_temp:.0f}°C, {rain_days} rainy days expected. {desc} currently."
    
    return {
        "location": place_name,
        "country": country_name,
        "latitude": lat,
        "longitude": lon,
        "current": {
            "temperature": current.get("temperature_2m"),
            "feels_like": current.get("apparent_temperature"),
            "humidity": current.get("relative_humidity_2m"),
            "wind_speed": current.get("wind_speed_10m"),
            "uv_index": current.get("uv_index"),
            "description": desc,
            "emoji": emoji,
            "precipitation": current.get("precipitation", 0)
        },
        "forecast_7_days": forecast,
        "weather_summary": weather_summary,
        "ai_advice": _get_weather_advice(forecast)
    }


def _get_weather_advice(forecast: list) -> str:
    """Generate simple AI-style weather advice"""
    rainy = [d for d in forecast if d.get("rain_probability", 0) > 60]
    sunny = [d for d in forecast if d.get("rain_probability", 0) < 20]
    
    if len(rainy) > 3:
        return "⛈️ Heavy rain expected most days. Pack a good raincoat and waterproof shoes. Consider indoor activities for flexibility."
    elif len(rainy) > 1:
        return f"🌦️ Rain expected on {len(rainy)} days. Plan outdoor activities on sunny days and keep indoor backup plans."
    elif len(sunny) > 5:
        return "☀️ Excellent weather! Great time to explore outdoors. Pack sunscreen and stay hydrated."
    else:
        return "🌤️ Mixed weather. Layering clothes is recommended for comfort throughout the day."