"""
Database module - Neon PostgreSQL via asyncpg
Tables: users, trips, itinerary_days, expenses, packing_items
"""

import asyncpg
import os
from typing import Optional
import json

# Global connection pool
_pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            dsn=os.getenv("DATABASE_URL"),
            min_size=2,
            max_size=10,
            command_timeout=30
        )
    return _pool


async def get_db():
    """FastAPI dependency for DB connection"""
    pool = await get_pool()
    async with pool.acquire() as conn:
        yield conn


async def init_db():
    """Create all tables if they don't exist"""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                email VARCHAR(255) UNIQUE NOT NULL,
                username VARCHAR(100) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                total_trips INT DEFAULT 0,
                total_countries INT DEFAULT 0,
                badges JSONB DEFAULT '[]'
            );

            CREATE TABLE IF NOT EXISTS trips (
                id SERIAL PRIMARY KEY,
                user_id INT REFERENCES users(id) ON DELETE CASCADE,
                destination VARCHAR(255) NOT NULL,
                country VARCHAR(100),
                start_date DATE,
                end_date DATE,
                duration_days INT,
                budget DECIMAL(10,2),
                travel_style VARCHAR(50),
                interests TEXT[],
                itinerary JSONB,
                packing_list JSONB DEFAULT '[]',
                status VARCHAR(50) DEFAULT 'planned',
                created_at TIMESTAMPTZ DEFAULT NOW(),
                cover_image_url TEXT,
                weather_data JSONB,
                safety_data JSONB
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id SERIAL PRIMARY KEY,
                trip_id INT REFERENCES trips(id) ON DELETE CASCADE,
                user_id INT REFERENCES users(id) ON DELETE CASCADE,
                category VARCHAR(100) NOT NULL,
                amount DECIMAL(10,2) NOT NULL,
                description TEXT,
                date DATE DEFAULT CURRENT_DATE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS chat_history (
                id SERIAL PRIMARY KEY,
                user_id INT REFERENCES users(id) ON DELETE CASCADE,
                trip_id INT REFERENCES trips(id) ON DELETE SET NULL,
                role VARCHAR(20) NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS packing_items (
                id SERIAL PRIMARY KEY,
                trip_id INT REFERENCES trips(id) ON DELETE CASCADE,
                category VARCHAR(100),
                item_name VARCHAR(255),
                is_packed BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS place_photos (
                id SERIAL PRIMARY KEY,
                trip_id INT REFERENCES trips(id) ON DELETE CASCADE,
                slot_key VARCHAR(50) NOT NULL,
                place_name TEXT NOT NULL,
                country VARCHAR(100) DEFAULT \'\',
                photo_url TEXT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE(trip_id, slot_key)
            );
        """)

        # ── Safe migrations ───────────────────────────────────────────────────
        await conn.execute("""
            ALTER TABLE trips ADD COLUMN IF NOT EXISTS food_recommendations JSONB DEFAULT '[]';
            ALTER TABLE trips ADD COLUMN IF NOT EXISTS hidden_gems JSONB DEFAULT '[]';
        """)

        # Add unique constraint on packing_items so UPSERT works correctly
        await conn.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = 'packing_items_trip_cat_item_unique'
                ) THEN
                    ALTER TABLE packing_items
                    ADD CONSTRAINT packing_items_trip_cat_item_unique
                    UNIQUE (trip_id, category, item_name);
                END IF;
            END$$;
        """)
    print("✅ Database initialized successfully")