"""
Web Search & Weather tools for Chanda AI.

Web search across Brave, Startpage, Mojeek and DuckDuckGo (official APIs
when a key is configured, otherwise the keyless ddgs scrapers), and
Open-Meteo API (free, no key required) for weather data.
Exposed as Gemini Live API function declarations.
"""

import logging
import os
import requests
import time
from typing import Any

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# The DuckDuckGo client was renamed from `duckduckgo_search` to `ddgs`.
# Accept either so the tool works on both old and new installs.
DDGS = None
for _module in ("ddgs", "duckduckgo_search"):
    try:
        DDGS = __import__(_module, fromlist=["DDGS"]).DDGS
        break
    except (ImportError, AttributeError):
        continue

if DDGS is None:
    logger.warning(
        "No ddgs client found — keyless web search is disabled. "
        "Install with: pip install ddgs"
    )

# ---------------------------------------------------------------------------
# Multi-engine Web Search
#
#   brave      — Brave's own independent index. Official API when BRAVE_API_KEY
#                is set (https://api-dashboard.search.brave.com), else ddgs scraper.
#   startpage  — Google results through Startpage's privacy proxy (ddgs scraper).
#   mojeek     — Mojeek's own independent index. Official API when MOJEEK_API_KEY
#                is set, else ddgs scraper.
#   duckduckgo — DuckDuckGo (ddgs scraper), falling back to DuckDuckGo's official
#                keyless Instant Answer API when the scraper is blocked.
#
# "auto" walks WEB_SEARCH_ENGINES (comma list) and returns the first engine
# that answers; "all" queries every engine and merges the results.
# ---------------------------------------------------------------------------

SEARCH_ENGINES = ("brave", "startpage", "mojeek", "duckduckgo")
_DEFAULT_ENGINE_ORDER = "brave,duckduckgo,startpage,mojeek"

_ddgs = DDGS(timeout=10) if DDGS else None

# Simple in-memory cache for search results (TTL: 5 minutes)
_search_cache = {}
_CACHE_TTL = 300  # 5 minutes

def _get_cached_result(cache_key: str) -> dict | None:
    """Get cached search result if not expired."""
    if cache_key in _search_cache:
        result, timestamp = _search_cache[cache_key]
        if time.time() - timestamp < _CACHE_TTL:
            return result
        else:
            del _search_cache[cache_key]
    return None

def _set_cached_result(cache_key: str, result: dict) -> None:
    """Cache search result with timestamp."""
    _search_cache[cache_key] = (result, time.time())


def _engine_order() -> list[str]:
    raw = os.getenv("WEB_SEARCH_ENGINES", _DEFAULT_ENGINE_ORDER)
    order = [e.strip().lower() for e in raw.split(",") if e.strip().lower() in SEARCH_ENGINES]
    return order or _DEFAULT_ENGINE_ORDER.split(",")


def _search_brave_api(query: str, max_results: int, key: str) -> list[dict]:
    resp = requests.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": max_results},
        headers={"Accept": "application/json", "X-Subscription-Token": key},
        timeout=10,
    )
    resp.raise_for_status()
    items = resp.json().get("web", {}).get("results", [])
    return [
        {"title": r.get("title", ""), "snippet": r.get("description", ""), "link": r.get("url", "")}
        for r in items
    ]


def _search_mojeek_api(query: str, max_results: int, key: str) -> list[dict]:
    resp = requests.get(
        "https://api.mojeek.com/search",
        params={"q": query, "t": max_results, "fmt": "json", "api_key": key},
        timeout=10,
    )
    resp.raise_for_status()
    items = resp.json().get("response", {}).get("results", [])
    return [
        {"title": r.get("title", ""), "snippet": r.get("desc", ""), "link": r.get("url", "")}
        for r in items
    ]


def _search_ddgs(query: str, max_results: int, backend: str) -> list[dict]:
    if _ddgs is None:
        raise RuntimeError("ddgs is not installed (pip install ddgs)")
    try:
        raw = _ddgs.text(query, max_results=max_results, backend=backend)
    except Exception as exc:
        # ddgs raises when an engine returns nothing (often a rate limit / captcha).
        if "no results" in str(exc).lower():
            return []
        raise
    return [
        {
            "title": r.get("title", ""),
            "snippet": r.get("body", r.get("snippet", "")),
            "link": r.get("href", r.get("link", "")),
        }
        for r in raw
    ]


def _search_ddg_instant(query: str, max_results: int) -> list[dict]:
    """DuckDuckGo's official keyless Instant Answer API.

    Only answers entity/topic queries (people, places, definitions), but it is
    not rate-limited like the HTML scraper, so it makes a good fallback.
    """
    resp = requests.get(
        "https://api.duckduckgo.com/",
        params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
        headers={"User-Agent": "Veronica/1.0"},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()

    results = []
    if data.get("Answer"):
        results.append({"title": "Instant answer", "snippet": str(data["Answer"]), "link": ""})
    if data.get("AbstractText"):
        results.append({
            "title": data.get("Heading") or query,
            "snippet": data["AbstractText"],
            "link": data.get("AbstractURL", ""),
        })

    # RelatedTopics mixes plain topics with {"Name": ..., "Topics": [...]} groups.
    topics = []
    for t in data.get("RelatedTopics", []):
        topics.extend(t.get("Topics", [t]))
    for t in topics:
        if t.get("Text") and t.get("FirstURL"):
            results.append({
                "title": t["Text"].split(" - ")[0],
                "snippet": t["Text"],
                "link": t["FirstURL"],
            })
    return results[:max_results]


def _search_engine(engine: str, query: str, max_results: int) -> list[dict]:
    """Run one engine, preferring its official API when a key is configured."""
    if engine == "brave" and (key := os.getenv("BRAVE_API_KEY")):
        return _search_brave_api(query, max_results, key)
    if engine == "mojeek" and (key := os.getenv("MOJEEK_API_KEY")):
        return _search_mojeek_api(query, max_results, key)
    if engine == "duckduckgo":
        try:
            results = _search_ddgs(query, max_results, backend=engine)
        except Exception as exc:
            logger.info("DuckDuckGo scraper failed (%s); trying Instant Answer API", exc)
            results = []
        return results or _search_ddg_instant(query, max_results)
    return _search_ddgs(query, max_results, backend=engine)


def _merge_results(per_engine: dict[str, list[dict]], max_results: int) -> list[dict]:
    """Round-robin merge, dropping duplicate URLs and noting which engines found each."""
    merged: dict[str, dict] = {}
    lists = list(per_engine.items())
    for i in range(max(len(r) for _, r in lists)):
        for engine, results in lists:
            if i >= len(results):
                continue
            r = results[i]
            url_key = r["link"].rstrip("/").lower()
            if url_key in merged:
                merged[url_key]["engines"].append(engine)
            else:
                merged[url_key] = {**r, "engines": [engine]}
    return list(merged.values())[:max_results]


@tool
def web_search(query: str, max_results: int = 5, engine: str = "auto") -> dict[str, Any]:
    """
    Search the web. Use for any factual question, current events, news, people, sports scores, stock prices, or anything the user asks that requires up-to-date information.
    engine: "auto" (default, first engine that answers), "brave" (independent index), "startpage" (Google results, no tracking),
    "mojeek" (independent index), "duckduckgo", or "all" (query every engine and merge). Pick a specific engine only when
    the user asks for one or wants a second opinion.
    """
    engine = (engine or "auto").strip().lower()
    if engine not in (*SEARCH_ENGINES, "auto", "all"):
        return {"error": f"Unknown engine '{engine}'. Use one of: auto, all, {', '.join(SEARCH_ENGINES)}."}

    try:
        max_results = min(max(1, int(max_results)), 10)
    except (TypeError, ValueError):
        max_results = 5

    cache_key = f"{engine}:{query}:{max_results}"
    cached = _get_cached_result(cache_key)
    if cached:
        logger.debug("Returning cached search result for: %s", query)
        return cached

    engines = [engine] if engine in SEARCH_ENGINES else _engine_order()
    errors: dict[str, str] = {}
    per_engine: dict[str, list[dict]] = {}

    for name in engines:
        try:
            results = _search_engine(name, query, max_results)
        except Exception as exc:
            logger.warning("web_search: %s failed: %s", name, exc)
            errors[name] = str(exc)
            continue
        if results:
            per_engine[name] = results
            if engine != "all":
                break
        else:
            errors[name] = "no results (possibly rate-limited)"

    if not per_engine:
        # Not cached — engines often recover from a rate limit within minutes.
        return {
            "count": 0,
            "query": query,
            "results": [],
            "engines_tried": errors,
            "summary": f"No results found for '{query}'.",
        }

    if len(per_engine) == 1:
        used, results = next(iter(per_engine.items()))
        results = results[:max_results]
    else:
        used = "+".join(per_engine)
        results = _merge_results(per_engine, max_results)

    result = {
        "count": len(results),
        "query": query,
        "engine": used,
        "results": results,
        "summary": f"Found {len(results)} result(s) for '{query}' via {used}.",
    }
    _set_cached_result(cache_key, result)
    return result


# ---------------------------------------------------------------------------
# Weather  (Open-Meteo — free, no API key)
# ---------------------------------------------------------------------------

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather interpretation codes → human descriptions
_WMO_CODES: dict[int, str] = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Foggy", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    66: "Light freezing rain", 67: "Heavy freezing rain",
    71: "Slight snowfall", 73: "Moderate snowfall", 75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers", 81: "Moderate rain showers", 82: "Violent rain showers",
    85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


# Cache for geocoding results (TTL: 1 hour)
_geocode_cache = {}
_GEOCODE_CACHE_TTL = 3600

def _get_cached_geocode(city: str) -> dict | None:
    """Get cached geocode result if not expired."""
    cache_key = city.lower().strip()
    if cache_key in _geocode_cache:
        result, timestamp = _geocode_cache[cache_key]
        if time.time() - timestamp < _GEOCODE_CACHE_TTL:
            return result
        else:
            del _geocode_cache[cache_key]
    return None

def _set_cached_geocode(city: str, result: dict) -> None:
    """Cache geocode result with timestamp."""
    cache_key = city.lower().strip()
    _geocode_cache[cache_key] = (result, time.time())

def _geocode(city: str) -> dict | None:
    """Resolve a city name to latitude / longitude via Open-Meteo geocoding."""
    # Check cache first
    cached = _get_cached_geocode(city)
    if cached:
        return cached

    try:
        resp = requests.get(
            _GEOCODE_URL,
            params={"name": city, "count": 5, "language": "en", "format": "json"},  # Get more results for disambiguation
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        results = data.get("results")
        if results:
            # Return first result but log all for debugging
            r = results[0]
            result = {
                "name": r.get("name", city),
                "country": r.get("country", ""),
                "lat": r["latitude"],
                "lon": r["longitude"],
                "timezone": r.get("timezone", "auto"),
            }
            _set_cached_geocode(city, result)
            return result
    except Exception as exc:
        logger.warning("Geocoding failed for '%s': %s", city, exc)
    return None


@tool
def check_weather(city: str) -> dict[str, Any]:
    """
    Get the current weather conditions and 3-day forecast for a city. Returns temperature, humidity, wind speed, and weather condition. Use when the user asks about weather, temperature, rain, or forecast.
    """
    geo = _geocode(city)
    if geo is None:
        return {"error": f"Could not find location '{city}'. Try a more specific city name."}

    try:
        resp = requests.get(
            _WEATHER_URL,
            params={
                "latitude": geo["lat"],
                "longitude": geo["lon"],
                "current": (
                    "temperature_2m,relative_humidity_2m,apparent_temperature,"
                    "weather_code,wind_speed_10m,wind_direction_10m"
                ),
                "daily": (
                    "temperature_2m_max,temperature_2m_min,"
                    "weather_code,precipitation_sum,sunrise,sunset"
                ),
                "timezone": geo["timezone"],
                "forecast_days": 3,
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.exception("Weather API failed for '%s'", city)
        return {"error": str(exc)}

    current = data.get("current", {})
    daily = data.get("daily", {})

    weather_code = current.get("weather_code", -1)
    condition = _WMO_CODES.get(weather_code, "Unknown")

    result = {
        "location": f"{geo['name']}, {geo['country']}",
        "current": {
            "temperature_c": current.get("temperature_2m"),
            "feels_like_c": current.get("apparent_temperature"),
            "humidity_percent": current.get("relative_humidity_2m"),
            "condition": condition,
            "wind_speed_kmh": current.get("wind_speed_10m"),
        },
        "forecast": [],
    }

    # Build multi-day forecast
    dates = daily.get("time", [])
    highs = daily.get("temperature_2m_max", [])
    lows = daily.get("temperature_2m_min", [])
    codes = daily.get("weather_code", [])
    rain = daily.get("precipitation_sum", [])
    sunrise = daily.get("sunrise", [])
    sunset = daily.get("sunset", [])

    for i in range(min(3, len(dates))):
        result["forecast"].append({
            "date": dates[i] if i < len(dates) else "",
            "high_c": highs[i] if i < len(highs) else None,
            "low_c": lows[i] if i < len(lows) else None,
            "condition": _WMO_CODES.get(codes[i], "Unknown") if i < len(codes) else "",
            "precipitation_mm": rain[i] if i < len(rain) else 0,
            "sunrise": sunrise[i] if i < len(sunrise) else "",
            "sunset": sunset[i] if i < len(sunset) else "",
        })

    temp = result["current"]["temperature_c"]
    result["summary"] = (
        f"Currently {condition.lower()} in {geo['name']}, "
        f"{temp}°C (feels like {result['current']['feels_like_c']}°C), "
        f"humidity {result['current']['humidity_percent']}%."
    )

    return result


# ---------------------------------------------------------------------------
# Gemini function declarations
# ---------------------------------------------------------------------------

WEB_LANGCHAIN_TOOLS = [
    web_search,
    check_weather
]


def get_web_tools() -> list[dict]:
    """Return the tools list ready to merge into LiveConnectConfig."""
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(WEB_LANGCHAIN_TOOLS)


def execute_web_function(name: str, args: dict) -> dict[str, Any]:
    """Dispatch a function call to the right web tool handler."""
    for t in WEB_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown web function: {name}"}
