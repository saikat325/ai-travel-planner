# ✈️ AI Travel Planner 
 An intelligent, full-stack travel planning platform powered by LangGraph agents, Groq's free LLaMA 70B, Tavily real-time search, Open-Meteo weather, and Neon PostgreSQL.

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     FRONTEND (HTML/CSS/JS)                   │
│  Dashboard · Itinerary · Budget · Packing · Chat · Safety    │
└──────────────────────┬──────────────────────────────────────┘
                       │ REST API (JWT auth)
┌──────────────────────▼──────────────────────────────────────┐
│                    FASTAPI BACKEND                            │
│                                                              │
│   ┌─────────────────────────────────────────────────┐       │
│   │            LANGGRAPH AGENT PIPELINE              │       │
│   │                                                  │       │
│   │  [Tavily Researcher] → [Itinerary Planner]       │       │
│   │         ↓                    ↓                   │       │
│   │   live events          llama-3.3-70b             │       │
│   │   safety alerts        day-by-day plan           │       │
│   │   visa info                  ↓                   │       │
│   │                       [Enricher Node]            │       │
│   │                       food + gems + budget       │       │
│   │                              ↓                   │       │
│   │                    [Safety+Packing Node]         │       │
│   │                    alerts + checklist            │       │
│   └─────────────────────────────────────────────────┘       │
│                                                              │
│   Open-Meteo (free weather) · Neon PostgreSQL (free DB)      │
└─────────────────────────────────────────────────────────────┘
```

## 🆓 Free Services Used

| Service | What For | Free Tier |
|---------|----------|-----------|
| **Groq** | LLaMA 3.3 70B + 8B inference | Free, fast |
| **Tavily** | Real-time web search | 1000 req/month |
| **Neon** | PostgreSQL database | 512MB free |
| **Open-Meteo** | Weather + forecasts | Unlimited free |
| **Vercel / Render** | Deployment | Free tier |

---

## 🚀 Quick Setup

### 1. Clone and install

```bash
git clone <your-repo>
cd ai-travel-planner/backend
pip install -r requirements.txt
```

### 2. Get your free API keys

**Groq** (llama-3.3-70b — free):
- Go to https://console.groq.com
- Create account → API Keys → Create Key
- Copy key starting with `gsk_...`

**Tavily** (real-time search — free):
- Go to https://tavily.com
- Sign up → Dashboard → Get API Key
- Copy key starting with `tvly-...`
- Free tier: **1000 searches/month**

**Neon PostgreSQL** (free database):
- Go to https://neon.tech
- Create account → New Project → Copy connection string
- Format: `postgresql://user:pass@host/db?sslmode=require`

### 3. Configure environment

```bash
cp .env.template .env
# Edit .env with your keys
nano .env
```

### 4. Run the backend

```bash
cd backend
python main.py
# Server starts at http://localhost:8000
```

### 5. Open the frontend

The FastAPI server serves the frontend automatically.
Just open http://localhost:8000 in your browser.

---

## 📁 Project Structure

```
ai-travel-planner/
├── backend/
│   ├── main.py              # FastAPI app entry point
│   ├── database.py          # Neon PostgreSQL + schema
│   ├── travel_agent.py      # 🧠 LangGraph multi-agent pipeline
│   ├── requirements.txt
│   └── routers/
│       ├── auth.py          # JWT register/login
│       ├── ai_agent.py      # Generate trip + chat + live search
│       ├── trips.py         # CRUD for saved trips
│       ├── weather.py       # Open-Meteo integration
│       └── expenses.py      # Expense tracker
│
└── frontend/
    ├── index.html           # Auth page
    ├── dashboard.html       # Main dashboard
    ├── css/
    │   ├── auth.css
    │   └── dashboard.css    # Full dark UI design system
    └── js/
        └── dashboard.js     # All frontend logic
```

---

## 🤖 LangGraph Agent Pipeline

The core AI runs as a **4-node LangGraph StateGraph**:

```
real_time_researcher → itinerary_planner → enricher → safety_packing
        ↑                      ↑               ↑              ↑
    Tavily API           llama-3.3-70b    llama-3.3-70b  llama-3.1-8b
  (live web data)       (main planner)   (food+gems)    (safety+packing)
```

**Node 1 — Real-time Researcher**: Runs 4 Tavily searches in parallel:
- Live events & festivals during travel dates
- Current safety alerts & scam warnings  
- Visa requirements (always up-to-date)
- Best time to visit & seasonal tips

**Node 2 — Itinerary Planner**: Uses llama-3.3-70b with live data context to generate a day-by-day JSON itinerary with morning/afternoon/evening slots, cost estimates, and insider tips.

**Node 3 — Enricher**: Generates food recommendations, hidden gems (not in guidebooks), budget breakdown with saving tips, cultural dos/don'ts.

**Node 4 — Safety + Packing**: Generates safety score, specific alerts using live Tavily data, emergency contacts, and a weather-aware smart packing list.

### Chat Assistant (also uses Tavily)

The floating chat widget detects "live" keywords (`current`, `today`, `events`, `safe`, `weather`, etc.) and auto-triggers a Tavily search to ground the response in real data.

---

## ✨ Features

- **🔍 Live Search Bar** — Press Enter on any query to get Tavily-powered real-time answers
- **🗺️ AI Itinerary** — Day-by-day with times, locations, costs, tips
- **🌦️ Weather** — 7-day forecast from Open-Meteo (no API key needed)
- **💰 Budget Tracker** — Donut chart + expense logger + AI saving tips
- **🧳 Smart Packing** — Progress bar, check-off items, print button
- **🍜 Food Explorer** — Must-try dishes, vegetarian tags, price ranges
- **🛡️ Safety Center** — Real-time alerts via Tavily, emergency numbers
- **💎 Hidden Gems** — AI-discovered non-touristy places
- **🤖 AI Chat** — Natural language trip modifications with live data
- **❤️ Saved Trips** — Persisted in Neon PostgreSQL per user
- **📄 Export PDF** — Browser print to PDF
- **🔐 JWT Auth** — Secure login/register with bcrypt

---

## 🎓 Academic Notes

This project demonstrates:
- **Multi-agent AI architecture** using LangGraph StateGraph
- **RAG-adjacent pattern**: real-time web retrieval (Tavily) → LLM synthesis
- **Full-stack development**: FastAPI backend + vanilla JS frontend
- **Production patterns**: JWT auth, async PostgreSQL, CORS, error handling
- **Free-tier engineering**: zero-cost production stack

---

## 📡 API Endpoints

```
POST /api/auth/register      Register new user
POST /api/auth/login         Login → JWT token
GET  /api/auth/me            Current user info

POST /api/ai/generate-trip   Full LangGraph pipeline
POST /api/ai/chat            AI chat (with live Tavily)
GET  /api/ai/search?q=...    Direct Tavily live search

GET  /api/weather/{city}     7-day forecast + current
GET  /api/trips/             List saved trips
GET  /api/trips/{id}         Get trip details
DELETE /api/trips/{id}       Delete trip

POST /api/expenses/          Add expense
GET  /api/expenses/trip/{id} Get trip expenses
DELETE /api/expenses/{id}    Delete expense
```
