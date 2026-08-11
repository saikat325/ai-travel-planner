"""
AI Travel Planner Pro - Main FastAPI Application
Backend: FastAPI + LangGraph + LangChain + Groq + Neon PostgreSQL
"""

from fastapi import FastAPI, HTTPException, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
import uvicorn
import os
from dotenv import load_dotenv

load_dotenv()

from routers import auth, trips, ai_agent, weather, expenses
from database import init_db

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup"""
    await init_db()
    yield

app = FastAPI(
    title="AI Travel Planner Pro",
    description="Master's Final Year Project - AI-Powered Travel Planning Platform",
    version="1.0.0",
    lifespan=lifespan
)

# CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount routers
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(trips.router, prefix="/api/trips", tags=["Trips"])
app.include_router(ai_agent.router, prefix="/api/ai", tags=["AI Agent"])
app.include_router(weather.router, prefix="/api/weather", tags=["Weather"])
app.include_router(expenses.router, prefix="/api/expenses", tags=["Expenses"])

# Serve frontend static assets (css, js) at root so relative paths like
# href="css/auth.css" resolve correctly without a /static prefix.
app.mount("/css", StaticFiles(directory="../frontend/css"), name="css")
app.mount("/js", StaticFiles(directory="../frontend/js"), name="js")

@app.get("/")
async def root():
    return FileResponse("../frontend/index.html")

@app.get("/dashboard.html")
async def dashboard():
    return FileResponse("../frontend/dashboard.html")

@app.get("/health")
async def health():
    return {"status": "healthy", "service": "AI Travel Planner Pro"}

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=7860, reload=True)