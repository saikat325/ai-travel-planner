"""
Expenses tracker router
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
import asyncpg
from datetime import date

from database import get_db
from routers.auth import verify_token

router = APIRouter()


class ExpenseCreate(BaseModel):
    trip_id: int
    category: str  # hotel, food, transport, activities, shopping, misc
    amount: float
    description: str
    expense_date: Optional[str] = None


@router.post("/")
async def add_expense(
    req: ExpenseCreate,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    expense_date = date.fromisoformat(req.expense_date) if req.expense_date else date.today()
    row = await db.fetchrow(
        """INSERT INTO expenses (trip_id, user_id, category, amount, description, date)
           VALUES ($1, $2, $3, $4, $5, $6) RETURNING *""",
        req.trip_id, token["user_id"], req.category, req.amount, req.description, expense_date
    )
    return dict(row)


@router.get("/trip/{trip_id}")
async def get_trip_expenses(
    trip_id: int,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    expenses = await db.fetch(
        "SELECT * FROM expenses WHERE trip_id = $1 AND user_id = $2 ORDER BY date DESC",
        trip_id, token["user_id"]
    )
    
    total = sum(e["amount"] for e in expenses)
    by_category = {}
    for e in expenses:
        cat = e["category"]
        by_category[cat] = by_category.get(cat, 0) + float(e["amount"])
    
    return {
        "expenses": [dict(e) for e in expenses],
        "total_spent": total,
        "by_category": by_category
    }


@router.delete("/{expense_id}")
async def delete_expense(
    expense_id: int,
    token: dict = Depends(verify_token),
    db: asyncpg.Connection = Depends(get_db)
):
    await db.execute(
        "DELETE FROM expenses WHERE id = $1 AND user_id = $2",
        expense_id, token["user_id"]
    )
    return {"message": "Deleted"}
