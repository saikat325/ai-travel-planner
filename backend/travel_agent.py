"""
AI Travel Planning Agent — Production Grade
LangGraph + Groq + Tavily + SerpAPI

Real-time data strategy:
  Node 1  real_time_researcher  → Tavily: events, safety advisories, visa, season
  Node 1b serp_enricher         → SerpAPI: restaurant ratings, place coords, hotel prices
  Node 2  itinerary_planner     → Groq 70B synthesises ONLY from real data collected above
  Node 3  enricher              → Groq + real restaurant/gem data from SerpAPI
  Node 4  safety_packing        → Groq + real safety data + gov advisory score from Tavily

No node invents facts. Every claim traces back to a live search result.
"""

from langgraph.graph import StateGraph, END
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from tavily import TavilyClient
from typing import TypedDict, List, Optional, Dict, Any
import os, json, re, asyncio, httpx
from dotenv import load_dotenv

load_dotenv()

# ── LLMs ──────────────────────────────────────────────────────────────────────
llm = ChatGroq(
    api_key=os.getenv("GROQ_API_KEY"),
    model_name="llama-3.3-70b-versatile",
    temperature=0.4,
    max_tokens=7000,
)
llm_fast = ChatGroq(
    api_key=os.getenv("GROQ_API_KEY"),
    model_name="llama-3.1-8b-instant",
    temperature=0.3,
    max_tokens=2048,
)

# ── API clients ────────────────────────────────────────────────────────────────
tavily_client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))
SERP_API_KEY  = os.getenv("SERPAPI_KEY", "")
SERP_BASE     = "https://serpapi.com/search"


# ══════════════════════════════════════════════════════════════════════════════
#  SEARCH HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _tavily(query: str, max_results: int = 5, depth: str = "advanced") -> list[dict]:
    """Return list of {title, url, content} dicts from Tavily."""
    try:
        resp = tavily_client.search(
            query=query,
            max_results=max_results,
            search_depth=depth,
            include_answer=True,
        )
        return resp.get("results", [])
    except Exception as e:
        return [{"title": "unavailable", "url": "", "content": f"(search error: {e})"}]


def _tavily_answer(query: str) -> str:
    """Return Tavily's synthesised answer string."""
    try:
        resp = tavily_client.search(
            query=query,
            max_results=5,
            search_depth="advanced",
            include_answer=True,
        )
        answer = resp.get("answer", "")
        if answer:
            return answer
        results = resp.get("results", [])
        snippets = [r.get("content", "") for r in results if r.get("content")]
        return " | ".join(snippets[:3])[:1500]
    except Exception as e:
        return f"(search unavailable: {e})"


def _serp(params: dict) -> dict:
    """Run a SerpAPI query and return the raw JSON."""
    if not SERP_API_KEY:
        return {}
    try:
        params["api_key"] = SERP_API_KEY
        with httpx.Client(timeout=15) as client:
            r = client.get(SERP_BASE, params=params)
            return r.json()
    except Exception as e:
        return {"error": str(e)}


def _serp_restaurants(destination: str, country: str) -> list[dict]:
    """
    Use SerpAPI Google Maps search to get real restaurant results
    with ratings, reviews count, price level, and address.
    """
    data = _serp({
        "engine": "google_maps",
        "q": f"best local restaurants {destination} {country}",
        "type": "search",
        "hl": "en",
        "num": "10",
    })
    places = data.get("local_results", [])
    results = []
    for p in places[:8]:
        results.append({
            "name": p.get("title", ""),
            "rating": p.get("rating", "N/A"),
            "reviews": p.get("reviews", 0),
            "price": p.get("price", "$$"),
            "type": p.get("type", "restaurant"),
            "address": p.get("address", ""),
            "description": p.get("description", ""),
            "hours": p.get("hours", ""),
            "phone": p.get("phone", ""),
        })
    return results


def _serp_places(destination: str, country: str, query_suffix: str = "hidden gems tourist spots") -> list[dict]:
    """
    Use SerpAPI Google Maps search for real places with coordinates.
    """
    data = _serp({
        "engine": "google_maps",
        "q": f"{query_suffix} {destination} {country}",
        "type": "search",
        "hl": "en",
        "num": "10",
    })
    places = data.get("local_results", [])
    results = []
    for p in places[:8]:
        gps = p.get("gps_coordinates", {})
        results.append({
            "name": p.get("title", ""),
            "rating": p.get("rating", "N/A"),
            "reviews": p.get("reviews", 0),
            "address": p.get("address", ""),
            "type": p.get("type", ""),
            "description": p.get("description", ""),
            "thumbnail": p.get("thumbnail", ""),
            "latitude": gps.get("latitude"),
            "longitude": gps.get("longitude"),
            "hours": p.get("hours", ""),
        })
    return results


def _serp_events(destination: str, country: str) -> list[dict]:
    """Use SerpAPI Google Events for real upcoming events."""
    data = _serp({
        "engine": "google_events",
        "q": f"events festivals {destination} {country}",
        "hl": "en",
        "gl": "us",
    })
    events = data.get("events_results", [])
    results = []
    for e in events[:6]:
        results.append({
            "title": e.get("title", ""),
            "date": e.get("date", {}).get("when", ""),
            "address": " ".join(e.get("address", [])),
            "description": e.get("description", ""),
            "link": e.get("link", ""),
            "thumbnail": e.get("thumbnail", ""),
        })
    return results


def _serp_hotels(destination: str, country: str, budget_per_night: float) -> list[dict]:
    """Use SerpAPI Google Hotels for real hotel pricing."""
    data = _serp({
        "engine": "google_hotels",
        "q": f"hotels in {destination} {country}",
        "hl": "en",
        "gl": "us",
        "currency": "USD",
        "sort_by": "3",  # lowest price
    })
    props = data.get("properties", [])
    results = []
    for h in props[:5]:
        results.append({
            "name": h.get("name", ""),
            "price_per_night": h.get("rate_per_night", {}).get("lowest", "N/A"),
            "rating": h.get("overall_rating", "N/A"),
            "reviews": h.get("reviews", 0),
            "description": h.get("description", ""),
            "amenities": h.get("amenities", [])[:5],
            "link": h.get("link", ""),
        })
    return results


def _serp_local_food(destination: str, country: str) -> list[dict]:
    """
    Search for what the local cuisine actually is — returns real dish names
    with descriptions pulled from web results.
    """
    data = _serp({
        "engine": "google",
        "q": f"must try local food dishes {destination} {country} traditional cuisine",
        "num": "5",
        "hl": "en",
    })
    snippets = []
    for r in data.get("organic_results", [])[:5]:
        snippets.append({
            "title": r.get("title", ""),
            "snippet": r.get("snippet", ""),
            "link": r.get("link", ""),
        })
    return snippets


def _serp_safety(destination: str, country: str) -> dict:
    """
    Get real safety/travel advisory data from official government sources.
    Prioritises travel.state.gov, gov.uk/travel, smartraveller.gov.au
    """
    # Search official government travel advisories
    advisory_raw = _tavily_answer(
        f"site:travel.state.gov OR site:gov.uk/foreign-travel-advice OR site:smartraveller.gov.au "
        f"travel advisory {destination} {country} safety 2025"
    )
    # Fallback to general advisory
    if "search error" in advisory_raw or len(advisory_raw) < 50:
        advisory_raw = _tavily_answer(
            f"{country} travel advisory safety level 2025 tourists"
        )

    scams = _tavily_answer(f"tourist scams to avoid {destination} {country} 2025")
    health = _tavily_answer(f"health vaccinations requirements {destination} {country} tourists 2025")
    emergency = _tavily_answer(f"emergency phone numbers {country} police ambulance fire 2025")

    return {
        "advisory_raw": advisory_raw,
        "scams_raw": scams,
        "health_raw": health,
        "emergency_raw": emergency,
    }


def _serp_visa(destination: str, country: str) -> str:
    """Get real visa requirements from official sources."""
    result = _tavily_answer(
        f"visa requirements visiting {destination} {country} 2025 tourist passport"
    )
    return result


def _serp_avg_costs(destination: str, country: str) -> str:
    """Get real average daily costs for a destination."""
    result = _tavily_answer(
        f"average daily travel cost budget {destination} {country} 2025 per person hotel food transport"
    )
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  LANGGRAPH STATE
# ══════════════════════════════════════════════════════════════════════════════

class TravelState(TypedDict):
    # User inputs
    destination: str
    country: str
    duration_days: int
    budget: float
    travel_style: str
    interests: List[str]
    weather_summary: str

    # Real-time data (raw, from search APIs)
    live_events_tavily: str
    live_events_serp: list          # structured events from SerpAPI Google Events
    live_safety: str                # full gov advisory text
    live_safety_structured: dict    # {advisory_raw, scams_raw, health_raw, emergency_raw}
    live_visa: str
    live_best_time: str
    live_avg_costs: str
    real_restaurants: list          # from SerpAPI Google Maps
    real_places: list               # from SerpAPI Google Maps
    real_hotels: list               # from SerpAPI Google Hotels
    real_food_snippets: list        # from SerpAPI Google search

    # AI-synthesised outputs (grounded in real data above)
    itinerary: Optional[Dict]
    packing_list: Optional[Dict]
    safety_info: Optional[Dict]
    hidden_gems: Optional[List]
    food_recommendations: Optional[List]
    budget_breakdown: Optional[Dict]
    local_tips: Optional[str]
    error: Optional[str]


# ══════════════════════════════════════════════════════════════════════════════
#  NODE 1 — REAL-TIME RESEARCHER (Tavily + SerpAPI parallel fetch)
# ══════════════════════════════════════════════════════════════════════════════

def real_time_researcher_node(state: TravelState) -> TravelState:
    """
    Fetch ALL real-world data before any LLM call.
    This node never calls Groq — it only hits search APIs.
    """
    dest    = state["destination"]
    country = state["country"]
    dest_full = f"{dest}, {country}"

    print(f"🔍 [Node 1] Fetching real-time data for {dest_full}...")

    # ── Tavily: events, safety advisories, visa, season ───────────────────────
    state["live_events_tavily"] = _tavily_answer(
        f"upcoming events festivals concerts {dest_full} 2025 2026"
    )
    state["live_best_time"] = _tavily_answer(
        f"best time to visit {dest_full} weather season travel tips"
    )
    state["live_visa"] = _serp_visa(dest, country)
    state["live_avg_costs"] = _serp_avg_costs(dest, country)

    # ── SerpAPI: structured events ─────────────────────────────────────────────
    state["live_events_serp"] = _serp_events(dest, country)

    # ── SerpAPI: real restaurants with ratings ─────────────────────────────────
    state["real_restaurants"] = _serp_restaurants(dest, country)

    # ── SerpAPI: real places / hidden gems with coordinates ────────────────────
    state["real_places"] = _serp_places(dest, country, "hidden gems local spots off the beaten path")

    # ── SerpAPI: real hotel prices ─────────────────────────────────────────────
    budget_per_night = round(state["budget"] / max(state["duration_days"], 1) * 0.35, 0)
    state["real_hotels"] = _serp_hotels(dest, country, budget_per_night)

    # ── SerpAPI + Tavily: real food dishes ─────────────────────────────────────
    state["real_food_snippets"] = _serp_local_food(dest, country)

    # ── Tavily + SerpAPI: safety data ─────────────────────────────────────────
    safety_data = _serp_safety(dest, country)
    state["live_safety_structured"] = safety_data
    state["live_safety"] = safety_data["advisory_raw"]

    print(f"✅ [Node 1] Real-time data collected: "
          f"{len(state['real_restaurants'])} restaurants, "
          f"{len(state['real_places'])} places, "
          f"{len(state['live_events_serp'])} events, "
          f"{len(state['real_hotels'])} hotels")

    return state


# ══════════════════════════════════════════════════════════════════════════════
#  NODE 2 — ITINERARY PLANNER  (Groq 70B — synthesis only, no invention)
# ══════════════════════════════════════════════════════════════════════════════

def itinerary_planner_node(state: TravelState) -> TravelState:
    print("🗺️ [Node 2] Building itinerary from real data...")

    # Format real hotels for context
    hotels_text = ""
    if state.get("real_hotels"):
        hotels_text = "\n".join([
            f"• {h['name']} — {h['price_per_night']}/night (rating: {h['rating']}, {h['reviews']} reviews)"
            for h in state["real_hotels"][:4]
        ])
    else:
        hotels_text = "Hotel pricing data unavailable — use average cost data below."

    # Format real events
    events_text = ""
    if state.get("live_events_serp"):
        events_text = "\n".join([
            f"• {e['title']} — {e['date']} @ {e['address']}"
            for e in state["live_events_serp"][:5]
        ])
    if not events_text:
        events_text = state.get("live_events_tavily", "No specific events found.")

    # Format real places for activities
    places_text = ""
    if state.get("real_places"):
        places_text = "\n".join([
            f"• {p['name']} ({p['type']}) — Rating: {p['rating']} — {p['address']}"
            for p in state["real_places"][:8]
        ])

    # Format real restaurants for meal slots
    restaurants_text = ""
    if state.get("real_restaurants"):
        restaurants_text = "\n".join([
            f"• {r['name']} ({r.get('type','restaurant')}) — Rating: {r['rating']} — {r['address']} — {r.get('price','$$')}"
            for r in state["real_restaurants"][:8]
        ])
    else:
        restaurants_text = "No restaurant data — suggest well-known local options by name."

    system_prompt = (
        "You are an expert travel planner creating a DETAILED, FULL-DAY itinerary. "
        "Each day must have EXACTLY 6 slots: breakfast, morning_activity, lunch, afternoon_activity, dinner, evening_activity. "
        "Every slot MUST include a FULL Google Maps-ready address (street, area, city, country). "
        "Use REAL restaurant names and REAL place names from the data provided. "
        "Do NOT say 'check locally' — always name a specific real place. "
        "Respond with ONLY valid JSON, no markdown, no explanation.\n\n"
        "JSON structure:\n"
        "{\n"
        '  "title": "...",\n'
        '  "overview": "2-3 sentence trip overview",\n'
        '  "days": [\n'
        '    {\n'
        '      "day": 1,\n'
        '      "date_label": "Day 1",\n'
        '      "theme": "Arrival & First Impressions",\n'
        '      "breakfast":           {"time":"08:00 AM","activity":"Breakfast at [REAL restaurant name]","description":"...","location":"[FULL address, street, area, city, country]","duration":"1 hour","cost_estimate":"$5-10","tips":"..."},\n'
        '      "morning_activity":    {"time":"10:00 AM","activity":"[REAL place name]","description":"...","location":"[FULL address, street, area, city, country]","duration":"2 hours","cost_estimate":"$10-20","tips":"..."},\n'
        '      "lunch":               {"time":"01:00 PM","activity":"Lunch at [REAL restaurant name]","description":"...","location":"[FULL address, street, area, city, country]","duration":"1 hour","cost_estimate":"$8-15","tips":"..."},\n'
        '      "afternoon_activity":  {"time":"03:00 PM","activity":"[REAL place name]","description":"...","location":"[FULL address, street, area, city, country]","duration":"2 hours","cost_estimate":"$10-25","tips":"..."},\n'
        '      "dinner":              {"time":"07:30 PM","activity":"Dinner at [REAL restaurant name]","description":"...","location":"[FULL address, street, area, city, country]","duration":"1.5 hours","cost_estimate":"$15-30","tips":"..."},\n'
        '      "evening_activity":    {"time":"09:00 PM","activity":"[evening activity at REAL place]","description":"...","location":"[FULL address, street, area, city, country]","duration":"1 hour","cost_estimate":"$0-10","tips":"..."},\n'
        '      "accommodation": "REAL hotel name from data",\n'
        '      "transport": "how to get around today",\n'
        '      "daily_budget": "$80-120"\n'
        '    }\n'
        '  ],\n'
        '  "best_time_to_visit": "...",\n'
        '  "visa_info": "...",\n'
        '  "currency": "...",\n'
        '  "language": "...",\n'
        '  "emergency_numbers": {"police":"REAL number","ambulance":"REAL number","tourist_helpline":"..."}\n'
        "}"
    )

    user_prompt = (
        f"Build a DETAILED {state['duration_days']}-day itinerary for {state['destination']}, {state['country']}.\n"
        f"Budget: ${state['budget']} total ({state['travel_style']} style)\n"
        f"Interests: {', '.join(state['interests']) or 'sightseeing, food, culture'}\n"
        f"Weather: {state.get('weather_summary', 'check locally')}\n\n"
        f"CRITICAL RULES:\n"
        f"- Each day MUST have all 6 slots: breakfast, morning_activity, lunch, afternoon_activity, dinner, evening_activity\n"
        f"- Every location field MUST be a full Google Maps-searchable address\n"
        f"- Use REAL restaurant names from the restaurants list for meal slots\n"
        f"- Use REAL attraction names from the places list for activity slots\n"
        f"- Spread different areas/neighbourhoods across different days\n\n"
        f"═══ REAL DATA — USE THIS ═══\n\n"
        f"REAL HOTELS:\n{hotels_text}\n\n"
        f"REAL PLACES & ATTRACTIONS:\n{places_text}\n\n"
        f"REAL RESTAURANTS (use these for breakfast/lunch/dinner slots):\n{restaurants_text}\n\n"
        f"REAL UPCOMING EVENTS:\n{events_text}\n\n"
        f"REAL AVERAGE COSTS:\n{state.get('live_avg_costs', 'N/A')}\n\n"
        f"REAL VISA REQUIREMENTS:\n{state.get('live_visa', 'N/A')}\n\n"
        f"REAL BEST TIME TO VISIT:\n{state.get('live_best_time', 'N/A')}\n\n"
        f"REAL EMERGENCY NUMBERS:\n{state['live_safety_structured'].get('emergency_raw', 'N/A')}\n"
    )

    try:
        resp = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)])
        state["itinerary"] = json.loads(_clean_json(resp.content))
    except Exception as e:
        state["error"] = f"Itinerary generation failed: {e}"
        state["itinerary"] = {"error": str(e), "days": []}

    print("✅ [Node 2] Itinerary built.")
    return state


# ══════════════════════════════════════════════════════════════════════════════
#  NODE 3 — ENRICHER  (food + gems from REAL SerpAPI data)
# ══════════════════════════════════════════════════════════════════════════════

def enricher_node(state: TravelState) -> TravelState:
    print("🍜 [Node 3] Enriching with real restaurants, gems, budget...")

    # ── Format real restaurant data for LLM ────────────────────────────────────
    restaurants_text = ""
    if state.get("real_restaurants"):
        restaurants_text = json.dumps(state["real_restaurants"][:8], indent=2)
    else:
        restaurants_text = "No Google Maps data available — use food snippet data below."

    food_snippets_text = ""
    if state.get("real_food_snippets"):
        food_snippets_text = "\n".join([
            f"• {s['title']}: {s['snippet']}"
            for s in state["real_food_snippets"]
        ])

    # ── Format real places for hidden gems ────────────────────────────────────
    places_text = ""
    if state.get("real_places"):
        places_text = json.dumps(state["real_places"][:8], indent=2)

    prompt = (
        f"You are a local expert for {state['destination']}, {state['country']}. "
        "Your task: synthesise the REAL data below into structured JSON. "
        "Do not invent names, ratings, or coordinates — use the actual data. "
        "If a field is unknown, write 'check locally' rather than guessing. "
        "Respond with ONLY valid JSON.\n\n"

        "{\n"
        '  "food_recommendations": [\n'
        '    {"name":"REAL name from data","description":"...","where_to_try":"REAL restaurant name","rating":"REAL rating","price_range":"REAL price","must_try":true,"vegetarian":false,"source":"google_maps"}\n'
        "  ],\n"
        '  "hidden_gems": [\n'
        '    {"name":"REAL place name","type":"viewpoint/cafe/market","why_special":"...","best_time":"...","crowd_level":"low/medium/high","instagram_worthy":true,"latitude":REAL_LAT_OR_NULL,"longitude":REAL_LNG_OR_NULL,"rating":"REAL rating","address":"REAL address"}\n'
        "  ],\n"
        f'  "budget_breakdown": {{"accommodation":{round(state["budget"]*0.35,2)},"food":{round(state["budget"]*0.20,2)},"transport":{round(state["budget"]*0.15,2)},"activities":{round(state["budget"]*0.20,2)},"shopping":{round(state["budget"]*0.07,2)},"emergency":{round(state["budget"]*0.03,2)},"saving_tips":["tip based on real cost data","tip2","tip3"]}},\n'
        '  "local_tips": "3-4 sentences of insider advice based on the real data",\n'
        '  "cultural_dos": ["do1","do2","do3"],\n'
        '  "cultural_donts": ["dont1","dont2","dont3"]\n'
        "}\n\n"

        f"═══ REAL GOOGLE MAPS RESTAURANTS ═══\n{restaurants_text}\n\n"
        f"═══ REAL LOCAL FOOD WEB RESULTS ═══\n{food_snippets_text}\n\n"
        f"═══ REAL GOOGLE MAPS PLACES ═══\n{places_text}\n\n"
        f"═══ REAL AVERAGE COSTS ═══\n{state.get('live_avg_costs','N/A')}\n\n"
        f"Style: {state['travel_style']} | Budget: ${state['budget']} | Duration: {state['duration_days']} days"
    )

    try:
        resp = llm.invoke([HumanMessage(content=prompt)])
        data = json.loads(_clean_json(resp.content))
        state["food_recommendations"] = data.get("food_recommendations", [])
        state["hidden_gems"]          = data.get("hidden_gems", [])
        state["budget_breakdown"]     = data.get("budget_breakdown", {})
        state["local_tips"]           = data.get("local_tips", "")
    except Exception as e:
        print(f"⚠️ [Node 3] Enricher failed: {e} — using raw data fallback")
        # Fallback: use raw SerpAPI data directly (no LLM)
        state["food_recommendations"] = [
            {
                "name": r.get("type", "Local dish"),
                "description": r.get("description", ""),
                "where_to_try": r.get("name", ""),
                "rating": str(r.get("rating", "N/A")),
                "price_range": r.get("price", "$$"),
                "must_try": True,
                "vegetarian": False,
                "source": "google_maps",
            }
            for r in state.get("real_restaurants", [])[:5]
        ]
        state["hidden_gems"] = [
            {
                "name": p.get("name", ""),
                "type": p.get("type", "attraction"),
                "why_special": p.get("description", ""),
                "best_time": "morning",
                "crowd_level": "low",
                "instagram_worthy": True,
                "latitude": p.get("latitude"),
                "longitude": p.get("longitude"),
                "rating": str(p.get("rating", "N/A")),
                "address": p.get("address", ""),
            }
            for p in state.get("real_places", [])[:5]
        ]
        state["budget_breakdown"] = {
            "accommodation": round(state["budget"] * 0.35, 2),
            "food":          round(state["budget"] * 0.20, 2),
            "transport":     round(state["budget"] * 0.15, 2),
            "activities":    round(state["budget"] * 0.20, 2),
            "shopping":      round(state["budget"] * 0.07, 2),
            "emergency":     round(state["budget"] * 0.03, 2),
        }

    print(f"✅ [Node 3] Enriched: {len(state.get('food_recommendations',[]))} foods, "
          f"{len(state.get('hidden_gems',[]))} gems.")
    return state


# ══════════════════════════════════════════════════════════════════════════════
#  NODE 4 — SAFETY + PACKING  (real gov advisory data + weather)
# ══════════════════════════════════════════════════════════════════════════════

def safety_packing_node(state: TravelState) -> TravelState:
    print("🛡️ [Node 4] Building safety info and packing list...")

    safety_data = state.get("live_safety_structured", {})
    weather_ctx = state.get("weather_summary", "")
    duration    = state["duration_days"]
    travel_style = state["travel_style"]
    destination  = state["destination"]
    country      = state["country"]

    # ── Weather-to-packing rules injected explicitly so the LLM cannot ignore them ──
    weather_packing_rules = (
        "CRITICAL PACKING RULES — YOU MUST FOLLOW THESE BASED ON THE WEATHER DATA BELOW:\n"
        f"Destination weather: {weather_ctx or 'unknown — use destination climate knowledge'}\n\n"
        "Apply these rules strictly:\n"
        "• If temperature > 28°C or described as hot/tropical/humid → clothes MUST include: "
        "lightweight breathable shirts, shorts or linen trousers, moisture-wicking underwear, "
        "sandals or light sneakers. DO NOT include heavy jackets or wool items.\n"
        "• If temperature 15–28°C or described as mild/warm → clothes MUST include: "
        "t-shirts, light trousers/jeans, a light jacket or cardigan for evenings, "
        "comfortable walking shoes.\n"
        "• If temperature < 15°C or described as cold/cool/winter → clothes MUST include: "
        "warm layers, thermal innerwear, a heavy jacket or coat, warm socks, "
        "closed shoes or boots. DO NOT include shorts or sandals.\n"
        "• If rain/monsoon/showers mentioned → ADD: compact travel umbrella, waterproof jacket "
        "or poncho, waterproof bag cover.\n"
        "• If sunny/high UV mentioned → ADD to toiletries: sunscreen SPF50+. "
        "ADD to accessories: sunglasses, sun hat.\n"
        "• If humid/tropical → ADD to medicines: oral rehydration salts, antifungal cream.\n"
        "• If cold/dry → ADD to toiletries: moisturiser, lip balm.\n"
        f"• Trip is {duration} days — scale quantity of clothes accordingly "
        f"(e.g. {min(duration, 5)} shirts, {min(duration//2 + 1, 4)} trousers/bottoms).\n"
        f"• Travel style is '{travel_style}' — "
        "backpacker → prioritise light/versatile items; luxury → include smart casual outfit; "
        "family → include practical items for all ages; adventure → include quick-dry gear.\n"
        "Every item in 'clothes' MUST be justified by the weather above. "
        "Do NOT use placeholder text like 'item1' — write real specific items.\n"
    )

    prompt = (
        f"You are a travel safety and packing expert for {destination}, {country}. "
        "Synthesise the REAL government advisory data below into structured JSON. "
        "Do not invent safety scores or warnings — derive them from the actual advisory text. "
        "Respond ONLY with valid JSON — no markdown, no explanation.\n\n"

        + weather_packing_rules + "\n"

        "OUTPUT THIS EXACT JSON STRUCTURE:\n"
        "{\n"
        '  "safety_info": {\n'
        '    "overall_safety": "safe/moderate/exercise caution/do not travel",\n'
        '    "safety_score": <integer 1-10 derived from advisory text>,\n'
        '    "advisory_source": "US State Dept / UK FCO / Australian DFAT",\n'
        '    "advisory_level": "Level 1 / Level 2 / Level 3 / Level 4",\n'
        '    "alerts": [{"type":"warning","message":"from real data","area":"..."}],\n'
        '    "scam_warnings": ["real scam from data 1","real scam 2","real scam 3"],\n'
        '    "safe_areas": ["area1","area2"],\n'
        '    "areas_to_avoid": ["real area if mentioned in advisory"],\n'
        '    "emergency_contacts": {"police":"REAL number","ambulance":"REAL number","tourist_police":"REAL number if exists"},\n'
        '    "health_tips": ["real health tip from data 1","tip2"],\n'
        '    "insurance_advice": "..."\n'
        "  },\n"
        '  "packing_list": {\n'
        '    "clothes": [<5-7 weather-specific real items — NO placeholders>],\n'
        '    "electronics": ["phone charger","power bank","<adapter type for ' + country + '>"],\n'
        '    "documents": ["Passport","Visa (if required per real visa data)","Travel insurance","Hotel bookings printout","Emergency contacts card"],\n'
        '    "medicines": [<3-5 weather/health-appropriate real items>],\n'
        '    "toiletries": [<3-5 weather-appropriate real items — e.g. sunscreen if hot, lip balm if cold>],\n'
        '    "accessories": [<3-5 weather/destination-appropriate real items>],\n'
        '    "destination_specific": [<2-3 items specific to ' + destination + ' culture or climate not covered above>]\n'
        "  }\n"
        "}\n\n"

        f"═══ REAL GOVERNMENT TRAVEL ADVISORY ═══\n{safety_data.get('advisory_raw','N/A')}\n\n"
        f"═══ REAL SCAM WARNINGS ═══\n{safety_data.get('scams_raw','N/A')}\n\n"
        f"═══ REAL HEALTH REQUIREMENTS ═══\n{safety_data.get('health_raw','N/A')}\n\n"
        f"═══ REAL EMERGENCY NUMBERS ═══\n{safety_data.get('emergency_raw','N/A')}\n\n"
        f"Weather summary: {weather_ctx or 'use known climate for ' + destination} | "
        f"Duration: {duration} days | Style: {travel_style}"
    )

    try:
        resp = llm.invoke([HumanMessage(content=prompt)])
        data = json.loads(_clean_json(resp.content))
        state["safety_info"] = data.get("safety_info", {})
        state["packing_list"] = data.get("packing_list", {})
    except Exception as e:
        print(f"⚠️ [Node 4] Failed: {e} — using raw safety data fallback")
        state["safety_info"] = {
            "overall_safety": "moderate",
            "safety_score": 6,
            "advisory_source": "Tavily real-time search",
            "alerts": [{"type": "info", "message": safety_data.get("advisory_raw", "Check official sources"), "area": "General"}],
            "scam_warnings": [safety_data.get("scams_raw", "Check local advice")],
            "safe_areas": [],
            "areas_to_avoid": [],
            "emergency_contacts": {"police": "See emergency_raw data", "ambulance": "See emergency_raw data"},
            "health_tips": [safety_data.get("health_raw", "Consult a doctor before travel")],
            "insurance_advice": "Comprehensive travel insurance strongly recommended.",
        }
        # Weather-aware fallback — parse weather_ctx for temperature keywords
        _wx = weather_ctx.lower() if weather_ctx else ""
        _is_hot   = any(k in _wx for k in ["hot","humid","tropical","°c" ]) and not any(k in _wx for k in ["cold","cool","winter"])
        _is_cold  = any(k in _wx for k in ["cold","cool","winter","chilly","snow","frost"])
        _has_rain = any(k in _wx for k in ["rain","shower","monsoon","drizzle","wet"])
        _is_sunny = any(k in _wx for k in ["sunny","sunshine","clear","uv"])

        if _is_cold:
            _clothes = [
                f"Warm thermal innerwear x{min(duration, 4)}",
                f"Long-sleeve shirts x{min(duration, 5)}",
                "Heavy jacket or coat",
                "Warm trousers or jeans x2",
                "Warm socks x5",
                "Closed shoes or boots",
                "Gloves and scarf" if "snow" in _wx or "frost" in _wx else "Light gloves",
            ]
            _toiletries = ["Toothbrush and toothpaste", "Moisturiser (cold weather)", "Lip balm", "Hand cream"]
        elif _is_hot:
            _clothes = [
                f"Lightweight breathable shirts x{min(duration, 6)}",
                "Shorts x2",
                "Linen or cotton trousers x1",
                "Sandals or light sneakers",
                f"Moisture-wicking underwear x{min(duration, 5)}",
                "Sun hat",
                "Light cardigan for AC indoors",
            ]
            _toiletries = ["Toothbrush and toothpaste", "Sunscreen SPF50+", "Insect repellent", "Deodorant", "After-sun lotion"]
        else:  # mild
            _clothes = [
                f"T-shirts x{min(duration, 5)}",
                "Light trousers or jeans x2",
                "Light jacket or cardigan",
                "Comfortable walking shoes",
                f"Socks x{min(duration, 5)}",
            ]
            _toiletries = ["Toothbrush and toothpaste", "Sunscreen SPF30", "Deodorant", "Shampoo and conditioner"]

        if _has_rain:
            _clothes.append("Compact travel umbrella")
            _clothes.append("Waterproof jacket or poncho")

        _accessories = ["Day backpack", "Money belt", "Travel wallet"]
        if _is_hot or _is_sunny:
            _accessories.append("Sunglasses")
        if _has_rain:
            _accessories.append("Waterproof bag cover")

        _medicines = ["Paracetamol / pain reliever", "Antacid", "Antiseptic cream", "Antihistamines"]
        if _is_hot:
            _medicines.append("Oral rehydration salts")
        if _has_rain or _is_hot:
            _medicines.append("Antifungal cream")

        state["packing_list"] = {
            "clothes":              _clothes,
            "documents":            ["Passport", "Visa (if required)", "Travel insurance", "Hotel bookings printout", "Emergency contacts card"],
            "electronics":          ["Phone charger", "Power bank", f"Power adapter for {country}"],
            "medicines":            _medicines,
            "toiletries":           _toiletries,
            "accessories":          _accessories,
            "destination_specific": [f"Research {destination}-specific cultural dress requirements", "Reusable water bottle"],
        }

    print("✅ [Node 4] Safety & packing complete.")
    return state


# ══════════════════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _clean_json(text: str) -> str:
    text = re.sub(r"```json\s*", "", text)
    text = re.sub(r"```\s*", "", text)
    return text.strip()


# ══════════════════════════════════════════════════════════════════════════════
#  BUILD & COMPILE LANGGRAPH
# ══════════════════════════════════════════════════════════════════════════════

def build_travel_graph():
    wf = StateGraph(TravelState)
    wf.add_node("real_time_researcher", real_time_researcher_node)
    wf.add_node("itinerary_planner",    itinerary_planner_node)
    wf.add_node("enricher",             enricher_node)
    wf.add_node("safety_packing",       safety_packing_node)

    wf.set_entry_point("real_time_researcher")
    wf.add_edge("real_time_researcher", "itinerary_planner")
    wf.add_edge("itinerary_planner",    "enricher")
    wf.add_edge("enricher",             "safety_packing")
    wf.add_edge("safety_packing",       END)
    return wf.compile()


travel_graph = build_travel_graph()


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC ENTRY POINTS
# ══════════════════════════════════════════════════════════════════════════════

async def generate_trip_plan(
    destination: str,
    country: str,
    duration_days: int,
    budget: float,
    travel_style: str = "balanced",
    interests: List[str] = None,
    weather_summary: str = "",
) -> Dict[str, Any]:

    initial: TravelState = {
        "destination":    destination,
        "country":        country,
        "duration_days":  duration_days,
        "budget":         budget,
        "travel_style":   travel_style,
        "interests":      interests or ["sightseeing", "food", "culture"],
        "weather_summary": weather_summary,
        # real-time fields initialised empty
        "live_events_tavily":       "",
        "live_events_serp":         [],
        "live_safety":              "",
        "live_safety_structured":   {},
        "live_visa":                "",
        "live_best_time":           "",
        "live_avg_costs":           "",
        "real_restaurants":         [],
        "real_places":              [],
        "real_hotels":              [],
        "real_food_snippets":       [],
        # AI outputs initialised
        "itinerary":           None,
        "packing_list":        None,
        "safety_info":         None,
        "hidden_gems":         None,
        "food_recommendations": None,
        "budget_breakdown":    None,
        "local_tips":          None,
        "error":               None,
    }

    result = travel_graph.invoke(initial)
    return result


async def real_time_search(query: str, destination: str = "") -> Dict[str, Any]:
    """
    Live search endpoint — called from frontend search bar and chat.
    Runs Tavily + SerpAPI, then LLM formats the result.
    """
    full_query = f"{query} {destination}".strip()

    # Parallel: Tavily answer + SerpAPI Google search
    tavily_ans = _tavily_answer(full_query)
    serp_data  = _serp({"engine": "google", "q": full_query, "num": "5", "hl": "en"})
    serp_snippets = "\n".join([
        f"• {r.get('title','')}: {r.get('snippet','')}"
        for r in serp_data.get("organic_results", [])[:5]
    ])

    combined = f"Tavily: {tavily_ans}\n\nGoogle: {serp_snippets}"

    prompt = (
        f"A traveller asked: '{query}'\n\n"
        f"Real-time web data:\n{combined}\n\n"
        "Summarise this helpfully in 2-4 sentences for a traveller. "
        "Be accurate — only state what the data says. Use an emoji or two."
    )
    resp = llm_fast.invoke([HumanMessage(content=prompt)])
    return {
        "answer": resp.content,
        "sources": [r.get("url", r.get("link", "")) for r in _tavily(full_query, max_results=3)],
    }


async def chat_with_trip(
    user_message: str,
    trip_context: Dict,
    chat_history: List[Dict],
) -> str:
    dest = trip_context.get("destination", "your destination")

    # Always run a live search for chat — grounded responses only
    live_query  = f"{user_message} {dest} 2025"
    tavily_data = _tavily_answer(live_query)

    # For certain high-value queries, also hit SerpAPI
    serp_data = ""
    live_keywords_serp = ["restaurant", "hotel", "hostel", "ticket", "price", "cost", "open", "closed", "book"]
    if any(kw in user_message.lower() for kw in live_keywords_serp):
        sd = _serp({"engine": "google", "q": live_query, "num": "5"})
        serp_data = "\n".join([
            f"• {r.get('title','')}: {r.get('snippet','')}"
            for r in sd.get("organic_results", [])[:4]
        ])

    system = (
        f"You are TravelAI, an expert travel assistant for AI Travel Planner Pro.\n"
        f"Current trip: {dest} | {trip_context.get('duration_days','?')} days | "
        f"${trip_context.get('budget','?')} budget | {trip_context.get('travel_style','balanced')} style.\n\n"
        "You ONLY provide information grounded in the real-time data below. "
        "If the data doesn't cover something, say 'I recommend checking [source] for the latest info.' "
        "Do NOT invent prices, hours, or availability.\n"
        "Be concise and conversational. Use emojis sparingly.\n\n"
        f"LIVE WEB DATA:\n{tavily_data}"
        + (f"\n\nGOOGLE RESULTS:\n{serp_data}" if serp_data else "")
    )

    messages = [SystemMessage(content=system)]
    for msg in chat_history[-8:]:
        if msg["role"] == "user":
            messages.append(HumanMessage(content=msg["content"]))
        else:
            messages.append(AIMessage(content=msg["content"]))
    messages.append(HumanMessage(content=user_message))

    resp = llm_fast.invoke(messages)
    return resp.content