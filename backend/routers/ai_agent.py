"""
AI Agent router — trip generation, chat, and real-time search
"""
from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel
from typing import List, Optional, Dict
import asyncpg, json, os, re

from database import get_db
from routers.auth import verify_token
from travel_agent import generate_trip_plan, chat_with_trip
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage

router = APIRouter()


# ── Google Flights deep-link helper ───────────────────────────────────────────
def build_google_flights_url(
    destination: str,
    start_date: Optional[str] = None,
    duration_days: Optional[int] = None,
) -> str:
    """
    Build a Google Flights search URL with trip criteria pre-filled.
    Uses the simple ?q= format which works reliably without any API key.

    Args:
        destination:   City / country name, e.g. "Tokyo" or "Tokyo, Japan"
        start_date:    ISO date string "YYYY-MM-DD" (optional)
        duration_days: Number of travel days used to compute return date (optional)

    Returns:
        A fully-formed Google Flights URL string.
    """
    from datetime import date, timedelta

    dest_slug = destination.strip().replace(" ", "+")
    query_parts = [f"Flights+to+{dest_slug}"]

    if start_date:
        try:
            dep = date.fromisoformat(start_date)
            query_parts.append(f"from+{dep.strftime('%Y-%m-%d')}")
            if duration_days and duration_days > 0:
                ret = dep + timedelta(days=duration_days)
                query_parts.append(f"return+{ret.strftime('%Y-%m-%d')}")
        except ValueError:
            pass  # bad date format — skip date params, URL still valid

    q = "+".join(query_parts)
    return f"https://www.google.com/travel/flights?q={q}"


# ── Google Hotels deep-link helper ────────────────────────────────────────────
def build_google_hotels_url(
    destination: str,
    start_date: Optional[str] = None,
    duration_days: Optional[int] = None,
) -> str:
    """
    Build a Google Hotels search URL with trip criteria pre-filled.
    Uses the simple ?q= format — no API key required.

    Args:
        destination:   City / country name, e.g. "Tokyo" or "Tokyo, Japan"
        start_date:    ISO date string "YYYY-MM-DD" (optional check-in date)
        duration_days: Number of travel days used to compute check-out date (optional)

    Returns:
        A fully-formed Google Hotels URL string.
    """
    from datetime import date, timedelta

    dest_slug = destination.strip().replace(" ", "+")
    q = f"Hotels+in+{dest_slug}"

    params = [f"q={q}"]

    if start_date:
        try:
            checkin = date.fromisoformat(start_date)
            params.append(f"dates={checkin.strftime('%Y-%m-%d')}")
            if duration_days and duration_days > 0:
                checkout = checkin + timedelta(days=duration_days)
                params.append(f"dates2={checkout.strftime('%Y-%m-%d')}")
        except ValueError:
            pass  # bad date format — skip date params, URL still valid

    return "https://www.google.com/travel/search?" + "&".join(params)


class GenerateTripRequest(BaseModel):
    destination: str
    country: str
    duration_days: int
    budget: float
    travel_style: str = "balanced"
    interests: List[str] = []
    start_date: Optional[str] = None
    weather_summary: str = ""


class ChatRequest(BaseModel):
    message: str
    trip_id: Optional[int] = None
    trip_context: Optional[Dict] = {}


# ── Generate full trip plan ────────────────────────────────────────────────────
@router.post("/generate-trip")
async def generate_trip(
    req: GenerateTripRequest,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    try:
        result = await generate_trip_plan(
            destination=req.destination,
            country=req.country,
            duration_days=req.duration_days,
            budget=req.budget,
            travel_style=req.travel_style,
            interests=req.interests,
            weather_summary=req.weather_summary,
        )

        # Embed budget_breakdown inside itinerary JSON so it persists to DB
        # (no schema change needed — it's read back via trip.itinerary.budget_breakdown)
        itinerary_data = result.get("itinerary", {}) or {}
        itinerary_data["budget_breakdown"] = result.get("budget_breakdown", {})

        trip_row = await db.fetchrow(
            """INSERT INTO trips
               (user_id, destination, country, duration_days, budget, travel_style,
                interests, itinerary, packing_list, status, safety_data,
                food_recommendations, hidden_gems)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,'planned',$10,$11,$12)
               RETURNING id""",
            token["user_id"],
            req.destination,
            req.country,
            req.duration_days,
            req.budget,
            req.travel_style,
            req.interests,
            json.dumps(itinerary_data),
            json.dumps(result.get("packing_list", {})),
            json.dumps(result.get("safety_info", {})),
            json.dumps(result.get("food_recommendations", [])),
            json.dumps(result.get("hidden_gems", [])),
        )

        await db.execute(
            "UPDATE users SET total_trips = total_trips + 1 WHERE id = $1",
            token["user_id"],
        )

        flight_url = build_google_flights_url(
            destination=req.destination,
            start_date=req.start_date,
            duration_days=req.duration_days,
        )
        hotel_url = build_google_hotels_url(
            destination=req.destination,
            start_date=req.start_date,
            duration_days=req.duration_days,
        )

        return {
            "trip_id": trip_row["id"],
            "itinerary": result.get("itinerary"),
            "food_recommendations": result.get("food_recommendations"),
            "hidden_gems": result.get("hidden_gems"),
            "budget_breakdown": result.get("budget_breakdown"),
            "safety_info": result.get("safety_info"),
            "packing_list": result.get("packing_list"),
            "local_tips": result.get("local_tips"),
            "live_events": result.get("live_events"),
            "flight_booking_url": flight_url,
            "hotel_booking_url":  hotel_url,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Trip generation failed: {e}")


# ── Chat with AI assistant ─────────────────────────────────────────────────────
@router.post("/chat")
async def chat(
    req: ChatRequest,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    history = await db.fetch(
        """SELECT role, content FROM chat_history
           WHERE user_id = $1 AND trip_id IS NOT DISTINCT FROM $2
           ORDER BY created_at DESC LIMIT 10""",
        token["user_id"], req.trip_id,
    )
    history_list = [{"role": r["role"], "content": r["content"]} for r in reversed(history)]

    response = await chat_with_trip(
        user_message=req.message,
        trip_context=req.trip_context or {},
        chat_history=history_list,
    )

    await db.execute(
        "INSERT INTO chat_history (user_id, trip_id, role, content) VALUES ($1,$2,$3,$4)",
        token["user_id"], req.trip_id, "user", req.message,
    )
    await db.execute(
        "INSERT INTO chat_history (user_id, trip_id, role, content) VALUES ($1,$2,$3,$4)",
        token["user_id"], req.trip_id, "assistant", response,
    )

    return {"response": response}


# ── Place photos — bulk GET (load all saved photos for a trip) ────────────────
@router.get("/place-photos/{trip_id}")
async def get_place_photos(
    trip_id: int,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    """
    Returns all previously-fetched place photos for a trip as a dict:
      { "day0_morning": "https://...", "day1_evening": "https://...", ... }
    Frontend loads this on render — zero SerpAPI calls for already-fetched slots.
    """
    rows = await db.fetch(
        "SELECT slot_key, photo_url FROM place_photos WHERE trip_id = $1",
        trip_id,
    )
    return {r["slot_key"]: r["photo_url"] for r in rows}


# ── Place photo — single fetch + persist ─────────────────────────────────────
@router.get("/place-photo")
async def place_photo(
    place:       str = Query(..., description="Place name"),
    country:     str = Query("",  description="Country — required for SerpAPI accuracy"),
    destination: str = Query("",  description="City/destination — prevents same-name ambiguity"),
    trip_id:     int = Query(..., description="Trip ID — used to persist the result"),
    slot_key:    str = Query(..., description="Unique slot key, e.g. day2_morning"),
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    """
    1. Check DB first — return instantly if already saved (zero SerpAPI on refresh).
    2. Build an unambiguous search query via Groq LLM.
    3. Call SerpAPI Google Images with that precise query.
    4. Persist the result so future refreshes never call SerpAPI again.
    """
    # ── Step 1: DB cache check ────────────────────────────────────────────────
    existing = await db.fetchrow(
        "SELECT photo_url FROM place_photos WHERE trip_id = $1 AND slot_key = $2",
        trip_id, slot_key,
    )
    if existing:
        return {"photo_url": existing["photo_url"], "source": "cache"}

    # ── Step 2: Clean place name ──────────────────────────────────────────────
    from travel_agent import _serp, SERP_API_KEY
    place_clean = _clean_place_name(place)
    if not place_clean:
        return {"photo_url": None, "source": "skipped_generic"}

    # ── Step 3: Use Groq LLM to build a precise, unambiguous image search query
    # This prevents "Gwalior Ghat India" matching the wrong city when
    # the same name exists in multiple places.
    query = await _build_image_query(place_clean, destination, country)

    try:
        data = _serp({
            "engine": "google_images",
            "q": query,
            "num": "10",
            "hl": "en",
            "safe": "active",
        })

        photo_url = None
        for img in (data.get("images_results") or [])[:10]:
            url = img.get("original") or img.get("thumbnail")
            # Skip tiny thumbnails, logos, icons (prefer landscape images)
            width  = img.get("original_width",  0) or 0
            height = img.get("original_height", 0) or 0
            if not url or not url.startswith("http"):
                continue
            # Prefer landscape images (wider than tall) — landmarks look better
            if width > 0 and height > 0 and height > width:
                continue
            photo_url = url
            break
        # Fallback: accept any image if landscape filter removed all
        if not photo_url:
            for img in (data.get("images_results") or [])[:5]:
                url = img.get("original") or img.get("thumbnail")
                if url and url.startswith("http"):
                    photo_url = url
                    break

        if not photo_url:
            return {"photo_url": None, "source": "api"}

        # ── Step 3: Persist to DB so refresh never calls SerpAPI again ────────
        await db.execute(
            """INSERT INTO place_photos (trip_id, slot_key, place_name, country, photo_url)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (trip_id, slot_key) DO UPDATE SET photo_url = EXCLUDED.photo_url""",
            trip_id, slot_key, place, country, photo_url,
        )

        return {"photo_url": photo_url, "source": "api"}

    except Exception as e:
        return {"photo_url": None, "error": str(e)}

@router.get("/search")
async def live_search(
    q: str = Query(..., description="Search query"),
    destination: str = Query("", description="Destination context"),
    token: dict = Depends(verify_token),
):
    """
    Live search powered by Tavily — used for:
    • Current events & festivals
    • Latest travel advisories
    • Real-time hotel / flight price hints
    • Breaking safety alerts
    """
    result = await real_time_search(query=q, destination=destination)
    return result


# ── LLM-powered image search query builder ───────────────────────────────────
async def _build_image_query(place: str, destination: str, country: str) -> str:
    """
    Use Groq LLM to produce a precise, unambiguous Google Images search query.

    Simple case:  "Bow Barracks" + "Kolkata" + "India"
    → LLM returns: "Bow Barracks Kolkata India"

    Ambiguous case: "Gwalior Ghat" exists in multiple Indian cities
    → LLM knows context is Kolkata → returns: "Gwalior Ghat Kolkata West Bengal India"

    Falls back to rule-based query if Groq is unavailable.
    """
    import httpx as _httpx

    groq_key = os.getenv("GROQ_API_KEY", "")
    # Fast fallback if no Groq key — just combine what we have
    if not groq_key:
        parts = [p for p in [place, destination, country] if p]
        return " ".join(parts)

    prompt = (
        f"You are building a Google Images search query to find a photo of a specific landmark.\n"
        f"Landmark: {place}\n"
        f"City/Destination: {destination or 'unknown'}\n"
        f"Country: {country or 'unknown'}\n\n"
        f"Rules:\n"
        f"1. Output ONLY the search query string — no explanation, no quotes, no punctuation.\n"
        f"2. Always include the city name to avoid ambiguity (e.g. same landmark name in multiple cities).\n"
        f"3. Keep it short: landmark + city + country only (3-6 words max).\n"
        f"4. Use English only.\n"
        f"5. Do NOT add words like 'photo', 'image', 'picture', 'landmark'.\n\n"
        f"Example output: Gwalior Ghat Kolkata India"
    )

    try:
        async with _httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": "llama-3.1-8b-instant",   # fast, cheap, sufficient
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 30,
                    "temperature": 0,
                }
            )
            data = resp.json()
            query = data["choices"][0]["message"]["content"].strip().strip('"').strip("'")
            # Safety: if LLM hallucinated something too long, fall back
            if query and len(query) < 80:
                return query
    except Exception:
        pass

    # Fallback: rule-based
    parts = [p for p in [place, destination, country] if p]
    return " ".join(parts)


# ── Place name cleaner (used by place-photo endpoint) ─────────────────────────
import re as _re

def _clean_place_name(name: str) -> str:
    """
    Extract a clean, English-only landmark name for SerpAPI Google Images.

    Handles mixed scripts, full addresses, verb prefixes, trailing noise.
    e.g.  "আই লাভ কলকাতা I Love KOLKATA attraction"  → "I Love Kolkata"
          "Visit St. Paul's Cathedral"                → "St. Paul's Cathedral"
          "Rabindra Sadan, 1A, Cathedral Rd, ..."     → "Rabindra Sadan"
    """
    if not name:
        return name

    # 1. Full address → take first segment only
    if name.count(',') >= 2:
        name = name.split(',')[0].strip()

    # 2. Mixed script → extract Latin/English runs only
    latin_parts = _re.findall(r"[A-Za-z0-9][A-Za-z0-9 '''.&()\-]*", name)
    if latin_parts:
        joined = ' '.join(latin_parts).strip()
        if len(joined) >= 3:
            name = joined

    # 3. Strip leading action verbs
    name = _re.sub(
        r'^(visit(ing)?|explore|exploring|discover(ing)?|see|tour(ing)?|go to|'
        r'head to|spend time at|attend(ing)?|check out|enjoy(ing)?|experience|'
        r'take a|stop at|walk (through|around|to)|go hiking in|hike (to|through)|'
        r'lunch (and visit )?to|dinner (and \S+ of( the)?)?|'
        r'breakfast at|lunch at|dinner at)\s+',
        '', name, flags=_re.IGNORECASE
    ).strip()

    # 4. Strip leading "the" / "a"
    name = _re.sub(r'^(the|a)\s+', '', name, flags=_re.IGNORECASE).strip()

    # 5. Strip trailing noise — year numbers, "area", "attraction" but NOT "Festival"
    name = _re.sub(
        r'\s+(and (its )?surroundings?|nearby|local area|surroundings?|attraction|event|\d{4})$',
        '', name, flags=_re.IGNORECASE
    ).strip()

    # 6. Reject generic/short leftovers including "local eatery", "local area" etc.
    junk_exact = {
        'local', 'area', 'nearby', 'food', 'eatery', 'restaurant',
        'market', 'hotel', 'accommodation', 'morning', 'afternoon', 'evening',
        'surroundings', 'relaxation', 'leisure', 'free time', 'rest'
    }
    if not name or len(name) < 4 or name.lower() in junk_exact:
        return ''
    # Reject "local <anything>"
    if _re.match(r'^local\s+\w+$', name, flags=_re.IGNORECASE):
        return ''
    # Reject generic instructions
    if _re.search(r'(check locally|recommendation|locally for)', name, flags=_re.IGNORECASE):
        return ''
    # Reject meal/activity combos — not real places
    if _re.match(r'^(farewell|welcome|final|opening|closing)\s+\w+$', name, flags=_re.IGNORECASE):
        return ''
    if _re.match(r'^(breakfast|lunch|dinner|brunch)(\s+and\s+\w+)?$', name, flags=_re.IGNORECASE):
        return ''
    if _re.search(r'^\w+\s+and\s+(relaxation|rest|leisure|shopping|dining|eating)$', name, flags=_re.IGNORECASE):
        return ''
    return name

# ── Unsplash hero image ───────────────────────────────────────────────────────
@router.get("/unsplash-hero")
async def unsplash_hero(
    q: str = Query(..., description="City name only, e.g. 'Kolkata', 'Boston'"),
    trip_id: Optional[int] = Query(None, description="Trip ID — used to cache image in DB"),
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    """
    Fetch a hero image for a destination city via Unsplash /search/photos.

    Cache strategy (per-trip, so each trip always shows its OWN image):
      1. If trip_id given → check DB cover_image_url first. Return instantly if set.
      2. Call Unsplash with exact city name as query, client_id as param.
      3. Save result to DB cover_image_url so future loads never call Unsplash again.
    """
    import httpx as _httpx

    city = q.strip()

    # ── Step 1: DB cache check (per trip_id) ─────────────────────────────────
    if trip_id:
        row = await db.fetchrow(
            "SELECT cover_image_url FROM trips WHERE id = $1 AND user_id = $2",
            trip_id, token["user_id"]
        )
        if row and row["cover_image_url"]:
            return {"url": row["cover_image_url"], "source": "cache"}

    # ── Step 2: Fetch from Unsplash ───────────────────────────────────────────
    access_key = os.getenv("UNSPLASH_ACCESS_KEY", "")
    if not access_key:
        return {"url": None, "error": "UNSPLASH_ACCESS_KEY not set"}

    try:
        async with _httpx.AsyncClient(timeout=12) as client:
            resp = await client.get(
                "https://api.unsplash.com/search/photos",
                params={
                    "query":     city,        # exact city name only — no country, no extras
                    "per_page":  5,
                    "client_id": access_key,  # key as query param (matches working test notebook)
                },
            )

            if resp.status_code != 200:
                return {"url": None, "error": f"Unsplash returned {resp.status_code}"}

            results = resp.json().get("results", [])
            if not results:
                return {"url": None, "error": "No results found"}

            photo        = results[0]
            url          = photo.get("urls", {}).get("regular") or photo.get("urls", {}).get("full")
            photographer = photo.get("user", {}).get("name", "")

            # ── Step 3: Persist to DB so this trip always shows the same image ──
            if trip_id and url:
                await db.execute(
                    "UPDATE trips SET cover_image_url = $1 WHERE id = $2 AND user_id = $3",
                    url, trip_id, token["user_id"]
                )

            return {"url": url, "photographer": photographer, "source": "unsplash"}

    except Exception as e:
        return {"url": None, "error": str(e)}

# ── Enrich Activity Endpoint ──────────────────────────────────────────────────

class EnrichActivityRequest(BaseModel):
    place_name: str
    destination: str
    trip_id: Optional[int] = None
    day_index: Optional[int] = None
    time: Optional[str] = None


@router.post("/enrich-activity")
async def enrich_activity(
    req: EnrichActivityRequest,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    """
    Given a place name + destination, use LLM to return a fully enriched
    activity slot with real address, description, duration, cost, and tips.
    """
    llm = ChatGroq(
        api_key=os.getenv("GROQ_API_KEY"),
        model_name="llama-3.1-8b-instant",
        temperature=0.3,
        max_tokens=512,
    )

    prompt = (
        f"You are a travel expert. Given the place/activity: \"{req.place_name}\" in {req.destination}.\n"
        f"Return ONLY a valid JSON object (no markdown, no explanation) with these fields:\n"
        f'{{"activity": "full name of place/activity", '
        f'"location": "full Google Maps-ready street address, area, city, country", '
        f'"description": "2 sentence description", '
        f'"duration": "X hours", '
        f'"cost_estimate": "$X-Y", '
        f'"tips": "one useful insider tip", '
        f'"time": "{req.time or "flexible"}"}}'
    )

    resp = llm.invoke([HumanMessage(content=prompt)])
    raw = resp.content.strip().replace("```json", "").replace("```", "").strip()

    try:
        slot = json.loads(raw)
    except Exception:
        # Fallback: minimal slot
        slot = {
            "activity": req.place_name,
            "location": req.destination,
            "description": f"Visit {req.place_name} in {req.destination}.",
            "duration": "2 hours",
            "cost_estimate": "varies",
            "tips": "Check opening hours before visiting.",
            "time": req.time or "flexible",
        }

    return {"slot": slot}

# ── Food Search Agent ─────────────────────────────────────────────────────────
@router.get("/food-search")
async def food_search(
    destination: str = Query(..., description="City name e.g. Kolkata"),
    country: str = Query("", description="Country for context"),
    token: dict = Depends(verify_token),
):
    """
    Groq LLM agent: returns famous local foods for the destination with
    name, description, must_try flag, vegetarian flag, price_range, where_to_try (location).
    Returns JSON array — no markdown, no preamble.
    """
    llm = ChatGroq(
        api_key=os.getenv("GROQ_API_KEY"),
        model_name="llama-3.3-70b-versatile",
        temperature=0.4,
        max_tokens=2000,
    )

    prompt = (
        f"You are a local food expert for {destination}{', ' + country if country else ''}.\n"
        f"List the 8 most famous and must-try local foods/dishes of {destination}.\n"
        f"For each dish include a REAL, SPECIFIC named restaurant/street/market in {destination} AND its approximate GPS coordinates.\n\n"
        f"Return ONLY a valid JSON array (no markdown, no explanation, no code fences) like this:\n"
        f'[{{"name":"Kathi Roll","description":"Spiced meat or paneer wrapped in flaky paratha, a Kolkata street food icon.","must_try":true,"vegetarian":false,"price_range":"Rs 30-80","where_to_try":"Nizam\'s Restaurant, New Market area, Kolkata","lat":22.5726,"lng":88.3530}}, ...]\n\n'
        f"Rules:\n"
        f"1. Output ONLY the JSON array, nothing else.\n"
        f"2. where_to_try must be a REAL named place/street/market in {destination}, not generic.\n"
        f"3. lat and lng must be real approximate GPS coordinates of that specific place in {destination}.\n"
        f"4. Include mix of vegetarian and non-vegetarian.\n"
        f"5. Price range in local currency.\n"
        f"6. Exactly 8 items.\n"
    )

    try:
        resp = llm.invoke([HumanMessage(content=prompt)])
        raw = resp.content.strip().replace("```json", "").replace("```", "").strip()
        # Extract JSON array
        start = raw.find("[")
        end   = raw.rfind("]") + 1
        if start != -1 and end > start:
            raw = raw[start:end]
        foods = json.loads(raw)
        return {"foods": foods, "destination": destination}
    except Exception as e:
        # Fallback minimal response so UI never crashes
        return {"foods": [], "destination": destination, "error": str(e)}