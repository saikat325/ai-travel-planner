"""
Trips router - save, get, update, delete trips
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import asyncpg
import json

from database import get_db
from routers.auth import verify_token

router = APIRouter()


@router.get("/recent")
async def get_recent_trips(db: asyncpg.Connection = Depends(get_db)):
    """
    Public endpoint — no auth required.
    Returns up to 12 trips with DISTINCT destinations (case-insensitive),
    ordered by most recently created, for the 'Recently Created Trip Plans' showcase.
    Only trips that have a cover image are included so every card looks good.
    """
    rows = await db.fetch("""
        SELECT DISTINCT ON (LOWER(destination))
            id, user_id, destination, country, duration_days, travel_style,
            cover_image_url, created_at, itinerary
        FROM trips
        WHERE cover_image_url IS NOT NULL
          AND cover_image_url <> ''
          AND itinerary IS NOT NULL
        ORDER BY LOWER(destination), created_at DESC
        LIMIT 12
    """)

    results = []
    for r in rows:
        itin = r["itinerary"]
        title = None
        if isinstance(itin, dict):
            title = itin.get("title")
        elif isinstance(itin, str):
            import json as _json
            try:
                title = _json.loads(itin).get("title")
            except Exception:
                pass

        results.append({
            "id":              r["id"],
            "user_id":         r["user_id"],
            "destination":     r["destination"],
            "country":         r["country"],
            "duration_days":   r["duration_days"],
            "travel_style":    r["travel_style"],
            "cover_image_url": r["cover_image_url"],
            "title":           title or f"{r['duration_days']}-Day Trip to {r['destination']}",
        })

    # Re-sort by variety — shuffle slightly so it's not always alphabetical
    import random
    random.shuffle(results)
    return results


@router.get("/")
async def get_trips(
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    trips = await db.fetch(
        """SELECT id, destination, country, duration_days, budget, travel_style,
                  status, created_at, start_date, end_date
           FROM trips WHERE user_id = $1 ORDER BY created_at DESC""",
        token["user_id"]
    )
    return [dict(t) for t in trips]


@router.get("/{trip_id}/public")
async def get_trip_public(
    trip_id: int,
    db: asyncpg.Connection = Depends(get_db)
):
    """
    Public read-only endpoint — no ownership check.
    Returns trip data for any user to view (but not modify).
    Includes user_id so the frontend can detect if the viewer owns the trip.
    """
    trip = await db.fetchrow(
        "SELECT * FROM trips WHERE id = $1",
        trip_id
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    row = dict(trip)
    for field in ['itinerary', 'packing_list', 'safety_data', 'weather_data', 'food_recommendations', 'hidden_gems']:
        if row.get(field) and isinstance(row[field], str):
            try:
                row[field] = json.loads(row[field])
            except:
                pass
    return row


@router.get("/{trip_id}")
async def get_trip(
    trip_id: int,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    trip = await db.fetchrow(
        "SELECT * FROM trips WHERE id = $1 AND user_id = $2",
        trip_id, token["user_id"]
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")
    
    row = dict(trip)
    # Parse JSON fields
    for field in ['itinerary', 'packing_list', 'safety_data', 'weather_data', 'food_recommendations', 'hidden_gems']:
        if row.get(field) and isinstance(row[field], str):
            try:
                row[field] = json.loads(row[field])
            except:
                pass
    return row


@router.delete("/{trip_id}")
async def delete_trip(
    trip_id: int,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    result = await db.execute(
        "DELETE FROM trips WHERE id = $1 AND user_id = $2",
        trip_id, token["user_id"]
    )
    if result == "DELETE 0":
        raise HTTPException(status_code=404, detail="Trip not found")
    return {"message": "Trip deleted"}


@router.patch("/{trip_id}/packing")
async def update_packing_item(
    trip_id: int,
    item_category: str,
    item_name: str,
    is_packed: bool,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    """Mark a packing item as packed/unpacked"""
    await db.execute(
        """INSERT INTO packing_items (trip_id, category, item_name, is_packed)
           VALUES ($1, $2, $3, $4)
           ON CONFLICT (trip_id, category, item_name) DO UPDATE SET is_packed = EXCLUDED.is_packed""",
        trip_id, item_category, item_name, is_packed
    )
    return {"message": "Updated"}


@router.get("/{trip_id}/packing")
async def get_packing_status(
    trip_id: int,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    """Return all saved packing states for a trip as a dict keyed by 'category-item_name'"""
    rows = await db.fetch(
        "SELECT category, item_name, is_packed FROM packing_items WHERE trip_id = $1",
        trip_id
    )
    return {f"{r['category']}-{r['item_name']}": r['is_packed'] for r in rows}


# ── Patch a single slot in a day's itinerary ─────────────────────────────────

class PatchSlotRequest(BaseModel):
    day_index: int
    slot_key: str
    slot_data: Optional[dict] = None   # None = delete, dict = upsert


@router.patch("/{trip_id}/patch-slot")
async def patch_slot(
    trip_id: int,
    req: PatchSlotRequest,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    """Update or delete a single slot in a day without overwriting the full itinerary."""
    trip = await db.fetchrow(
        "SELECT itinerary FROM trips WHERE id = $1 AND user_id = $2",
        trip_id, token["user_id"]
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    itin = trip["itinerary"]
    if isinstance(itin, str):
        itin = json.loads(itin)

    days = itin.get("days", [])
    if req.day_index >= len(days):
        raise HTTPException(status_code=400, detail="Day index out of range")

    if req.slot_data is None:
        # Delete — remove the key entirely
        days[req.day_index].pop(req.slot_key, None)
    else:
        # Upsert — add/update the slot
        days[req.day_index][req.slot_key] = req.slot_data

    itin["days"] = days
    await db.execute(
        "UPDATE trips SET itinerary = $1::jsonb WHERE id = $2 AND user_id = $3",
        json.dumps(itin), trip_id, token["user_id"]
    )
    return {"message": "Slot updated", "day_index": req.day_index, "slot_key": req.slot_key}

# ── Save food recommendations for a trip ──────────────────────────────────────

class SaveFoodRequest(BaseModel):
    food_recommendations: list


@router.post("/{trip_id}/save-food")
async def save_food(
    trip_id: int,
    req: SaveFoodRequest,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db),
):
    """Persist food_recommendations fetched by the food-search agent into the trip row."""
    await db.execute(
        "UPDATE trips SET food_recommendations = $1::jsonb WHERE id = $2 AND user_id = $3",
        json.dumps(req.food_recommendations), trip_id, token["user_id"]
    )
    return {"message": "Food saved"}