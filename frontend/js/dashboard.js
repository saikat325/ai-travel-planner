/* ══════════════════════════════════════════════
   DASHBOARD JS — AI Travel Planner Pro
   Handles: auth guard, trip generation, panels,
   weather, chat (with Tavily), budget charts,
   packing, food, safety, gems, saved trips
══════════════════════════════════════════════ */

const API = window.location.origin;

// ── Auth guard ─────────────────────────────────
const token = localStorage.getItem('travel_token');
const user  = JSON.parse(localStorage.getItem('travel_user') || '{}');
if (!token) window.location.href = '/';

// ── App state ──────────────────────────────────
let state = {
  currentTripId: null,
  currentTrip: null,   // full result from /generate-trip
  travelStyle: 'backpacker',
  expenses: [],
  packingStatus: {},   // { "item name": true/false }
  budget: 1000,
  readOnly: false,     // true when viewing another user's trip
};

// ── Init ───────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  // Set user info in sidebar
  document.getElementById('user-name').textContent  = user.username || user.email || 'Traveller';
  document.getElementById('user-trips').textContent = (user.total_trips || 0) + ' trips planned';
  document.getElementById('user-avatar').textContent = (user.username || 'T')[0].toUpperCase();

  // Load saved trips on startup
  loadSavedTrips();

  // Load public recent trip plans showcase
  loadRecentTrips();

  // Weather updates live as user types (debounced 600ms) + on blur
  let _wxDebounce = null;
  function _triggerWeather() {
    const dest    = document.getElementById('dest').value.trim();
    const country = document.getElementById('country').value.trim();
    if (dest.length >= 3) fetchWeather(dest, country);
  }
  document.getElementById('dest').addEventListener('input', () => {
    clearTimeout(_wxDebounce);
    _wxDebounce = setTimeout(_triggerWeather, 600);
  });
  document.getElementById('dest').addEventListener('blur', _triggerWeather);
  // Re-fetch if country changes while destination is filled
  document.getElementById('country').addEventListener('input', () => {
    clearTimeout(_wxDebounce);
    _wxDebounce = setTimeout(_triggerWeather, 600);
  });


});

// ══════════════════════════════════════════════
//  NAVIGATION
// ══════════════════════════════════════════════
function showPanel(name) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
  document.getElementById(`panel-${name}`).classList.add('active');
  event.currentTarget.classList.add('active');
}

function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
}

function logout() {
  localStorage.clear();
  window.location.href = '/';
}

// ══════════════════════════════════════════════
//  TRAVEL STYLE SELECTION
// ══════════════════════════════════════════════
function selectStyle(btn, style) {
  document.querySelectorAll('.style-pill').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  state.travelStyle = style;
}

// ══════════════════════════════════════════════
//  INTERESTS DROPDOWN
// ══════════════════════════════════════════════
function toggleInterestsDropdown() {
  const dd = document.getElementById('interests-dropdown');
  dd.classList.toggle('open');
}

function updateInterestsLabel() {
  const checked = [...document.querySelectorAll('.interest-chip input:checked')].map(i => i.value);
  const label = document.getElementById('interests-label');
  if (!checked.length) { label.textContent = 'Select interests…'; return; }
  label.textContent = checked.length === 1
    ? checked[0].charAt(0).toUpperCase() + checked[0].slice(1)
    : `${checked.length} interests selected`;
}

// Close dropdown when clicking outside
document.addEventListener('click', e => {
  const dd = document.getElementById('interests-dropdown');
  if (dd && !dd.contains(e.target)) dd.classList.remove('open');
});

// ══════════════════════════════════════════════
//  WEATHER
// ══════════════════════════════════════════════
async function fetchWeather(city, country = '') {
  try {
    const res = await apiFetch(`/api/weather/${encodeURIComponent(city)}?country=${encodeURIComponent(country)}`);
    renderWeather(res);
    return res.weather_summary || '';
  } catch { return ''; }
}

function renderWeather(wx) {
  const cur = wx.current || {};
  // Topbar chip
  document.getElementById('wx-emoji').textContent = cur.emoji || '🌡️';
  document.getElementById('wx-temp').textContent  = (cur.temperature != null ? cur.temperature + '°C' : '--');

  // Weather card
  document.getElementById('wx-main').innerHTML = `
    <div class="wx-current">
      <span class="wx-emoji-big">${cur.emoji || '🌡️'}</span>
      <div>
        <div class="wx-temp-big">${cur.temperature ?? '--'}°C</div>
        <div class="wx-desc">${cur.description || ''} · Feels ${cur.feels_like ?? '--'}°C</div>
      </div>
    </div>
  `;
  document.getElementById('wx-details').innerHTML = `
    <div class="wx-detail-chip">💧 ${cur.humidity ?? '--'}%</div>
    <div class="wx-detail-chip">💨 ${cur.wind_speed ?? '--'} km/h</div>
    <div class="wx-detail-chip">☀️ UV ${cur.uv_index ?? '--'}</div>
    <div class="wx-detail-chip">🌧️ ${cur.precipitation ?? 0}mm</div>
  `;

  // 7-day forecast
  const fc = wx.forecast_7_days || [];
  document.getElementById('forecast-row').innerHTML = fc.map(d => {
    const dayLabel = new Date(d.date).toLocaleDateString('en', { weekday: 'short' });
    return `<div class="forecast-day">
      <div class="f-day">${dayLabel}</div>
      <div class="f-emoji">${d.emoji}</div>
      <div>${d.temp_max ?? '--'}°</div>
      <div class="f-rain">💧${d.rain_probability ?? 0}%</div>
    </div>`;
  }).join('');

  document.getElementById('wx-advice').textContent = wx.ai_advice || '';
}

// ══════════════════════════════════════════════
//  GENERATE TRIP
// ══════════════════════════════════════════════
async function generateTrip() {
  const dest    = document.getElementById('dest').value.trim();
  const country = document.getElementById('country').value.trim();
  const days    = parseInt(document.getElementById('duration').value);
  const budget  = parseFloat(document.getElementById('budget').value);
  const interests = [...document.querySelectorAll('.interest-chip input:checked')].map(i => i.value);

  if (!dest) { alert('Please enter a destination!'); return; }

  // Update state
  state.budget = budget;

  // UI loading state
  const btn = document.getElementById('generate-btn');
  btn.disabled = true;
  document.getElementById('generate-label').classList.add('hidden');
  document.getElementById('generate-loader').classList.remove('hidden');
  // Fetch weather first so agent can use it
  const wxSummary = await fetchWeather(dest, country);

  try {
    const result = await apiFetch('/api/ai/generate-trip', 'POST', {
      destination: dest,
      country: country,
      duration_days: days,
      budget: budget,
      travel_style: state.travelStyle,
      interests: interests,
      weather_summary: wxSummary,
    });

    // Store result
    state.readOnly            = false;  // user's own freshly generated trip
    state.currentTripId       = result.trip_id;
    state.flightBookingUrl    = result.flight_booking_url || null;
    state.hotelBookingUrl     = result.hotel_booking_url  || null;
    state.currentTrip         = { destination: dest, country, duration_days: days, budget, travel_style: state.travelStyle };
    _hideReadOnlyBanner();

    // Render everything — inject destination/country so renderItinerary always has them
    result.destination        = dest;
    result.country            = country;
    renderItinerary(result);
    renderBudget(result.budget_breakdown, budget);
    renderPacking(result.packing_list);
    renderLiveEvents(result.live_events);

    // Food: show skeleton immediately, then fetch from dedicated food agent in background
    renderFoodSkeleton(dest);
    fetchAndRenderFood(dest, country, result.trip_id);

    // Load expenses for this trip
    loadExpenses(result.trip_id);



    // Auto-navigate to itinerary
    setTimeout(() => {
      document.querySelectorAll('.nav-item')[1].click();
    }, 600);

  } catch (err) {
    alert('Generation failed: ' + err.message);
    console.error(err);
  } finally {
    btn.disabled = false;
    document.getElementById('generate-label').classList.remove('hidden');
    document.getElementById('generate-loader').classList.add('hidden');
  }
}

// ══════════════════════════════════════════════
//  GOOGLE MAPS INTEGRATION
// ══════════════════════════════════════════════

/**
 * Returns true if a location string looks like LLM advice text
 * rather than an actual mappable place name.
 * These strings must NOT be sent to Google Maps.
 */
function isJunkLocation(loc) {
  if (!loc || loc.trim().length < 3) return true;
  const lower = loc.toLowerCase();
  // Typical LLM filler patterns
  const junkPhrases = [
    'check locally', 'ask locally', 'varies', 'budget-friendly',
    'average cost', 'per day', 'including hotel', 'food, and transport',
    'not available', 'tbd', 'to be decided', 'multiple locations',
    'various locations', 'see description', 'nearby', 'local area'
  ];
  return junkPhrases.some(p => lower.includes(p));
}

/**
 * Layer A — open a single pin in Google Maps (no API key needed).
 * Validates location before opening.
 */
function openSinglePin(locationName, destination) {
  if (isJunkLocation(locationName)) {
    alert("This location could not be mapped — the AI returned a description instead of a place name.");
    return;
  }
  const query = destination ? `${locationName}, ${destination}` : locationName;
  window.open(
    `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`,
    '_blank', 'noopener'
  );
}

/** Decode base64 args from data-* attributes then call openSinglePin */
function openSinglePinB64(locB64, destB64) {
  try {
    const loc  = decodeURIComponent(escape(atob(locB64)));
    const dest = decodeURIComponent(escape(atob(destB64)));
    openSinglePin(loc, dest);
  } catch(e) { console.error('Pin decode error:', e); }
}

// ══════════════════════════════════════════════
//  DESTINATION HERO IMAGE — Unsplash API (via backend)
// ══════════════════════════════════════════════

/**
 * Fetch a destination hero image URL from the backend,
 * which calls the Unsplash API with the access key securely.
 * Falls back to a placeholder if unavailable.
 */
async function fetchUnsplashHeroUrl(destination, tripId) {
  try {
    const q      = encodeURIComponent(destination.trim());
    const tidParam = tripId ? `&trip_id=${tripId}` : '';
    const res = await fetch(`${API}/api/ai/unsplash-hero?q=${q}${tidParam}`, {
      headers: { 'Authorization': 'Bearer ' + token }
    });
    const data = await res.json();
    return { url: data.url || null, source: data.source || 'unsplash' };
  } catch {
    return { url: null, source: null };
  }
}

// ══════════════════════════════════════════════
//  RENDER ITINERARY
// ══════════════════════════════════════════════
function renderItinerary(result) {
  const itin = result.itinerary || {};
  const days  = itin.days || [];

  // Title
  document.getElementById('itin-title').textContent = itin.title || 'Your Itinerary';

  // Overview
  const ovDiv = document.getElementById('itin-overview');
  ovDiv.style.display = 'block';
  document.getElementById('itin-overview-text').textContent = itin.overview || '';
  document.getElementById('itin-meta').innerHTML = [
    itin.currency    ? `💱 ${itin.currency}` : '',
    itin.language    ? `🗣️ ${itin.language}` : '',
    itin.visa_info   ? `📋 ${itin.visa_info.slice(0,60)}` : '',
    itin.best_time_to_visit ? `🌞 ${itin.best_time_to_visit.slice(0,60)}` : '',
  ].filter(Boolean).map(t => `<span class="itin-meta-chip">${t}</span>`).join('');

  // Destination city for Google Maps URL disambiguation
  // result.destination is always set (passed explicitly from loadExistingTrip and generateTrip)
  const mapDest = (itin.destination || result.destination || '').trim();

  // Timeline (render HTML first, then async-inject photos)
  document.getElementById('timeline').innerHTML = days.map((day, idx) => {
    // Base64-encode day JSON to safely embed in data-* attributes
    const dayB64  = btoa(unescape(encodeURIComponent(JSON.stringify(day))));
    const destB64 = btoa(unescape(encodeURIComponent(JSON.stringify(mapDest))));
    return `
    <div class="timeline-day">
      <div class="day-header" id="day-hdr-${idx}">
        <div class="day-header-left" onclick="toggleDay(this.closest('.day-header'))">
          <div class="day-num">${day.day}</div>
          <div>
            <div class="day-theme">${day.theme || 'Day ' + day.day}</div>
            <div style="font-size:.75rem;color:var(--muted)">${day.date_label || ''}</div>
          </div>
        </div>
        <div class="day-header-right">
          <span class="day-budget">${day.daily_budget || ''}</span>
          <span class="day-chevron" onclick="toggleDay(this.closest('.day-header'))">▼</span>
        </div>
      </div>
      <div class="day-body ${idx === 0 ? 'open' : ''}">
        <div class="time-slots" id="slots-day-${idx}">
          ${(day.breakfast || day.morning_activity || day.lunch || day.afternoon_activity || day.dinner || day.evening_activity)
            ? /* NEW 6-slot format */ `
              ${renderSlot(day.breakfast,          '🍳 Breakfast',          mapDest, idx, 'breakfast')}
              ${renderSlot(day.morning_activity,   '🌅 Morning Activity',   mapDest, idx, 'morning_activity')}
              ${renderSlot(day.lunch,              '🍽️ Lunch',              mapDest, idx, 'lunch')}
              ${renderSlot(day.afternoon_activity, '☀️ Afternoon Activity', mapDest, idx, 'afternoon_activity')}
              ${renderSlot(day.dinner,             '🍜 Dinner',             mapDest, idx, 'dinner')}
              ${renderSlot(day.evening_activity,   '🌙 Evening',            mapDest, idx, 'evening_activity')}
              ${renderCustomSlots(day, mapDest, idx)}`
            : /* OLD 3-slot format fallback */ `
              ${renderSlot(day.morning,   '🌅 Morning',   mapDest, idx, 'morning')}
              ${renderSlot(day.afternoon, '☀️ Afternoon', mapDest, idx, 'afternoon')}
              ${renderSlot(day.evening,   '🌙 Evening',   mapDest, idx, 'evening')}
              ${renderCustomSlots(day, mapDest, idx)}`
          }
        </div>
        ${!state.readOnly ? `<button class="btn-add-activity" onclick="openAddActivityModal(${idx}, '${mapDest.replace(/'/g, "\\'")}')">
          + Add activity
        </button>` : ''}
        <div class="day-footer">
          ${day.accommodation ? `<div class="day-footer-chip">🏨 ${day.accommodation}</div>` : ''}
          ${day.transport     ? `<div class="day-footer-chip">🚗 ${day.transport}</div>` : ''}
        </div>
      </div>
    </div>`;
  }).join('');

  // ── Auto-sort all days by time after DOM is built ─────────────────────
  days.forEach((_, idx) => sortDaySlotsByTime(idx));

  // ── Hero destination image — each trip gets its own image, cached in DB ──
  const tripCountry = (itin.country || '').trim();
  // IMPORTANT: never fall back to #dest input — that bleeds the last-searched city into old trips
  // Use result.destination (always explicitly passed) as the reliable source of truth
  const tripDest    = (itin.destination || result.destination || mapDest || '').trim();
  const heroTitle   = itin.title || (tripDest + ' Trip');
  const tripId      = itin.trip_id || state.currentTripId || null;

  // IMPORTANT: only use the url explicitly on THIS result — never bleed state.currentTrip's image
  const cachedUrl   = itin.cover_image_url || null;

  // Insert hero shell immediately (shimmer while image loads)
  let heroEl = document.getElementById('itin-hero');
  if (!heroEl) {
    heroEl = document.createElement('div');
    heroEl.id = 'itin-hero';
    const timeline = document.getElementById('timeline');
    timeline.parentNode.insertBefore(heroEl, timeline);
  }
  heroEl.innerHTML = `
    <div class="itin-hero-inner itin-hero-loading">
      <div class="itin-hero-overlay">
        <h2 class="itin-hero-title">${escHtml(heroTitle)}</h2>
        <span class="itin-hero-credit">📷 Photo via Unsplash</span>
      </div>
    </div>`;

  function _injectHeroImage(url, source) {
    const inner  = heroEl.querySelector('.itin-hero-inner');
    const credit = heroEl.querySelector('.itin-hero-credit');
    if (!inner || !url) return;
    inner.classList.remove('itin-hero-loading');
    const img   = document.createElement('img');
    img.src     = url;
    img.alt     = escHtml(heroTitle);
    img.loading = 'lazy';
    img.onerror = () => { inner.style.background = 'var(--surface2)'; img.remove(); };
    inner.insertBefore(img, inner.firstChild);
    if (credit && source === 'cache') credit.textContent = '📷 Photo via Unsplash';
  }

  if (cachedUrl) {
    // Already in DB — show instantly, no API call
    _injectHeroImage(cachedUrl, 'cache');
  } else {
    // New trip or not yet fetched — call Unsplash, backend saves to DB
    fetchUnsplashHeroUrl(tripDest, tripId).then(({url, source}) => {
      _injectHeroImage(url, source);
    });
  }

  // ── Booking cards: Flights + Hotels (below hero, above Day 1) ─────────
  const flightUrl = result.flight_booking_url || null;
  const hotelUrl  = result.hotel_booking_url  || null;
  const destLabel = escHtml(tripDest || 'your destination');

  let bookingWrap = document.getElementById('booking-cards-wrap');
  if (!bookingWrap) {
    bookingWrap = document.createElement('div');
    bookingWrap.id = 'booking-cards-wrap';
    const timeline = document.getElementById('timeline');
    timeline.parentNode.insertBefore(bookingWrap, timeline);
  }

  bookingWrap.innerHTML = [
    flightUrl ? `
      <div class="booking-card">
        <div class="booking-card-left">
          <div class="booking-card-icon">✈️</div>
          <div class="booking-card-text">
            <div class="booking-card-title">Find flights to ${destLabel}</div>
            <div class="booking-card-sub">Search live prices on Google Flights</div>
          </div>
        </div>
        <button class="booking-card-btn booking-card-btn--flight"
                onclick="window.open('${flightUrl}','_blank','noopener')">
          Search Flights →
        </button>
      </div>` : '',

    hotelUrl ? `
      <div class="booking-card">
        <div class="booking-card-left">
          <div class="booking-card-icon">🏨</div>
          <div class="booking-card-text">
            <div class="booking-card-title">Find hotels in ${destLabel}</div>
            <div class="booking-card-sub">Browse live availability on Google Hotels</div>
          </div>
        </div>
        <button class="booking-card-btn booking-card-btn--hotel"
                onclick="window.open('${hotelUrl}','_blank','noopener')">
          Search Hotels →
        </button>
      </div>` : '',
  ].join('');
}

// Known fixed slot keys — anything else is a user-added custom slot
const KNOWN_SLOT_KEYS = new Set([
  'breakfast','morning_activity','lunch','afternoon_activity','dinner','evening_activity',
  'morning','afternoon','evening',
  // metadata keys that are NOT slots
  'day','date_label','theme','accommodation','transport','daily_budget'
]);

function renderCustomSlots(day, mapDest, dayIdx) {
  return Object.keys(day)
    .filter(k => !KNOWN_SLOT_KEYS.has(k) && day[k] && typeof day[k] === 'object' && day[k].activity)
    .map(k => renderSlot(day[k], '⭐ Custom', mapDest, dayIdx, k))
    .join('');
}

function renderSlot(slot, label, mapDest, dayIdx, slotKey) {
  const mealKeys = ['breakfast', 'lunch', 'dinner'];
  const slotClass = mealKeys.includes(slotKey) ? 'slot slot-meal' : 'slot slot-activity';
  // Don't render empty/deleted slots at all
  if (!slot) return '';

  // Only show the Maps button + photo if location is a real, mappable place
  const hasValidLoc = slot.location && !isJunkLocation(slot.location);
  // Strip verb prefixes from activity name before Maps search
  // e.g. "Sunset at Millennium Park" → "Millennium Park"
  //      "Visit Bow Barracks"        → "Bow Barracks"
  //      "Breakfast at Flurys"       → "Flurys"
  //      "Lunch at Ilustrado Restaurant" → "Ilustrado Restaurant"
  const prefixPattern = /^(breakfast at|lunch at|dinner at|sunset at|sunrise at|visit(ing)?|explore|stroll through|walk in|walk at|boating at|art appreciation at|relax at|evening walk at|attend|stargazing at)\s+/i;
  const cleanActivityName = (slot.activity || '').replace(prefixPattern, '').trim();
  const placeNameForMap = cleanActivityName
    ? `${cleanActivityName}${mapDest ? ', ' + mapDest : ''}`
    : (hasValidLoc ? slot.location : '');
  const locB64  = hasValidLoc ? btoa(unescape(encodeURIComponent(placeNameForMap))) : '';
  const destB64pin = btoa(unescape(encodeURIComponent('')));
  const pinBtn = hasValidLoc
    ? `<button class="btn-map-pin"
         title="Open in Google Maps"
         data-loc="${locB64}"
         data-dest="${destB64pin}"
         onclick="openSinglePinB64(this.dataset.loc, this.dataset.dest)"
       >📍 Maps</button>`
    : '';

  return `
    <div class="${slotClass}" id="slot-${slotKey}-card">
      ${!state.readOnly ? `<button class="btn-delete-slot" title="Delete this activity" onclick="deleteSlotCard(this, '${slotKey}')">🗑</button>` : ''}
      <div class="slot-time">${slot.time || label}</div>
      <div class="slot-title">${slot.activity || ''}</div>
      <div class="slot-location-row">
        <span class="slot-location">📍 ${slot.location || ''}</span>
        ${pinBtn}
      </div>
      <div class="slot-desc">${slot.description || ''}</div>
      <div class="slot-meta">
        ${slot.duration     ? `<span class="slot-tag">⏱ ${slot.duration}</span>` : ''}
        ${slot.cost_estimate? `<span class="slot-tag">💵 ${slot.cost_estimate}</span>` : ''}
      </div>
      ${slot.tips ? `<div class="slot-tip">💡 ${slot.tips}</div>` : ''}
    </div>`;
}

// ══════════════════════════════════════════════
//  ADD / DELETE ACTIVITY
// ══════════════════════════════════════════════

// In-memory copy of current itinerary days for editing
let _editableDays = [];

function _syncEditableDays() {
  // Pull from state or re-parse from rendered data-day attributes
  _editableDays = [];
  document.querySelectorAll('[data-day]').forEach(btn => {
    try {
      const day = JSON.parse(decodeURIComponent(escape(atob(btn.dataset.day))));
      _editableDays.push(day);
    } catch(e) {}
  });
}

async function deleteSlotCard(btn, slotKey) {
  if (!confirm('Delete this activity?')) return;
  const card = btn.closest('.slot, .slot-meal, .slot-activity');
  const slotsContainer = card.parentElement;
  const dayBody = slotsContainer.closest('.day-body');
  const dayHeader = dayBody.previousElementSibling;
  const dayIdx = parseInt(dayHeader.id.replace('day-hdr-', ''));

  // Remove from DOM immediately for instant feedback
  const nextSibling = card.nextSibling;
  card.remove();

  // Save to DB — restore card if it fails
  const ok = await _patchAndSaveItinerary(dayIdx, slotKey, null);
  if (!ok) {
    // Restore the card
    slotsContainer.insertBefore(card, nextSibling);
    alert('Could not delete — please try again.');
  }
}

// ── Add Activity Modal ─────────────────────────────────────────────────────
let _addModalDayIdx = null;
let _addModalDest   = '';

function openAddActivityModal(dayIdx, dest) {
  _addModalDayIdx = dayIdx;
  _addModalDest   = dest;
  document.getElementById('add-activity-input').value  = '';
  document.getElementById('add-activity-hour').value   = '';
  document.getElementById('add-activity-ampm').value   = '';
  document.getElementById('add-activity-error').textContent = '';
  document.getElementById('add-activity-modal').style.display = 'flex';
  document.getElementById('add-activity-input').focus();
}

function closeAddActivityModal() {
  document.getElementById('add-activity-modal').style.display = 'none';
}

// ── Time helpers for auto-sort ─────────────────────────────────────────────

/**
 * Convert a time string like "9:00 AM", "1:30 PM", "13:00" to minutes since midnight.
 * Returns Infinity if the string can't be parsed (card goes to end).
 */
function _timeToMinutes(timeStr) {
  if (!timeStr) return Infinity;
  const s = timeStr.trim().toUpperCase();

  // 12-hour with AM/PM  e.g. "9:00 AM", "01:30 PM"
  const m12 = s.match(/^(\d{1,2})(?::(\d{2}))?\s*(AM|PM)$/);
  if (m12) {
    let h = parseInt(m12[1], 10);
    const min = parseInt(m12[2] || '0', 10);
    const ampm = m12[3];
    if (ampm === 'AM' && h === 12) h = 0;
    if (ampm === 'PM' && h !== 12) h += 12;
    return h * 60 + min;
  }

  // 24-hour e.g. "13:00", "08:30"
  const m24 = s.match(/^(\d{1,2}):(\d{2})$/);
  if (m24) {
    return parseInt(m24[1], 10) * 60 + parseInt(m24[2], 10);
  }

  return Infinity;
}

/**
 * Insert newCard into slotsContainer so that all cards remain sorted by the
 * time displayed in their .slot-time element.
 * Cards without a parseable time are placed at the end.
 */
function _insertCardSorted(slotsContainer, newCard) {
  const newTime = _timeToMinutes(newCard.querySelector('.slot-time')?.textContent);
  const existingCards = [...slotsContainer.querySelectorAll('.slot, .slot-meal, .slot-activity')];

  // Find first existing card whose time is strictly greater than newCard's time
  const insertBefore = existingCards.find(card => {
    const t = _timeToMinutes(card.querySelector('.slot-time')?.textContent);
    return t > newTime;
  });

  if (insertBefore) {
    slotsContainer.insertBefore(newCard, insertBefore);
  } else {
    slotsContainer.appendChild(newCard);
  }
}

/**
 * Re-sort all cards within a given day's slot container by time.
 * Called after renderItinerary so even AI-generated days are time-ordered.
 */
function sortDaySlotsByTime(dayIdx) {
  const container = document.getElementById(`slots-day-${dayIdx}`);
  if (!container) return;
  const cards = [...container.querySelectorAll('.slot, .slot-meal, .slot-activity')];
  // Detach all, sort, re-append — preserves event listeners via references
  cards.sort((a, b) => {
    const ta = _timeToMinutes(a.querySelector('.slot-time')?.textContent);
    const tb = _timeToMinutes(b.querySelector('.slot-time')?.textContent);
    return ta - tb;
  });
  cards.forEach(c => container.appendChild(c));
}

// ── Submit add-activity modal ──────────────────────────────────────────────

async function submitAddActivity() {
  const placeName = document.getElementById('add-activity-input').value.trim();
  const hourVal   = document.getElementById('add-activity-hour').value;
  const ampmVal   = document.getElementById('add-activity-ampm').value;
  const errEl     = document.getElementById('add-activity-error');

  if (!placeName) { errEl.textContent = 'Please enter a place or activity name.'; return; }

  // Time is mandatory
  if (!hourVal || !ampmVal) {
    errEl.textContent = 'Please select both an hour and AM/PM — time is required so the card auto-sorts correctly.';
    // Highlight the selects
    ['add-activity-hour','add-activity-ampm'].forEach(id => {
      const el = document.getElementById(id);
      if (!el.value) { el.style.borderColor = '#f26b6b'; setTimeout(() => el.style.borderColor = '', 2000); }
    });
    return;
  }

  const timeVal = `${hourVal}:00 ${ampmVal}`;

  const btn = document.getElementById('add-activity-submit');
  btn.disabled = true;
  btn.textContent = '🔍 AI is adding...';
  errEl.textContent = '';

  try {
    // Ask AI to enrich the place with location details
    const res = await apiFetch('/api/ai/enrich-activity', 'POST', {
      place_name: placeName,
      destination: _addModalDest,
      trip_id: state.currentTripId,
      day_index: _addModalDayIdx,
      time: timeVal,
    });

    const newSlot = res.slot;
    // ALWAYS use user-selected time — AI often returns wrong AM/PM or ignores it entirely
    newSlot.time = timeVal;

    // Build card
    const slotsContainer = document.getElementById(`slots-day-${_addModalDayIdx}`);
    const tempDiv = document.createElement('div');
    const slotKey = `custom_${Date.now()}`;
    tempDiv.innerHTML = renderSlot(newSlot, '⭐ Custom', _addModalDest, _addModalDayIdx, slotKey);
    const newCard = tempDiv.firstElementChild;

    // Insert in time-sorted position (not just append)
    _insertCardSorted(slotsContainer, newCard);

    // Save to DB — undo DOM insert if it fails
    const ok = await _patchAndSaveItinerary(_addModalDayIdx, slotKey, newSlot);
    if (!ok) {
      newCard.remove();
      errEl.textContent = 'Could not save activity to database. Please try again.';
      return;
    }

    closeAddActivityModal();
  } catch(err) {
    errEl.textContent = 'Failed to add activity: ' + err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = '✅ Add to Trip';
  }
}

async function _patchAndSaveItinerary(dayIdx, slotKey, slotData) {
  console.log('[patch] currentTripId:', state.currentTripId, 'dayIdx:', dayIdx, 'slotKey:', slotKey, 'slotData:', slotData);
  if (!state.currentTripId) {
    console.error('[patch] FAILED — no currentTripId');
    return false;
  }
  try {
    const result = await apiFetch(`/api/trips/${state.currentTripId}/patch-slot`, 'PATCH', {
      day_index: dayIdx,
      slot_key: slotKey,
      slot_data: slotData,
    });
    console.log('[patch] SUCCESS:', result);
    return true;
  } catch(e) {
    console.error('[patch] FAILED — API error:', e.message);
    return false;
  }
}

function toggleDay(header) {
  header.classList.toggle('open');
  header.nextElementSibling.classList.toggle('open');
}

function renderLiveEvents(rawText) {
  if (!rawText) return;
  document.getElementById('live-events-card').style.display = 'block';
  document.getElementById('live-events-content').innerHTML = `<p style="font-size:.85rem;color:var(--muted);line-height:1.6">${rawText}</p>`;
}

// ══════════════════════════════════════════════
//  RENDER BUDGET (donut chart via Canvas)
// ══════════════════════════════════════════════
function renderBudget(breakdown = {}, totalBudget) {
  const cats = [
    { key: 'accommodation', label: 'Hotel',      color: '#3ecfcf' },
    { key: 'food',          label: 'Food',       color: '#7c6af7' },
    { key: 'transport',     label: 'Transport',  color: '#f7c06a' },
    { key: 'activities',    label: 'Activities', color: '#4ade80' },
    { key: 'shopping',      label: 'Shopping',   color: '#f26b6b' },
    { key: 'emergency',     label: 'Emergency',  color: '#63b3ed' },
  ];

  const vals  = cats.map(c => breakdown[c.key] || 0);
  const total = vals.reduce((a, b) => a + b, 0) || totalBudget;

  drawDonut('budget-chart', cats.map(c => c.color), vals);
  document.getElementById('donut-center').innerHTML = `$${Math.round(total).toLocaleString()}<br><small>total</small>`;

  document.getElementById('budget-legend').innerHTML = cats.map((c, i) => `
    <div class="legend-item">
      <div class="legend-dot" style="background:${c.color}"></div>
      <span class="legend-label">${c.label}</span>
      <span class="legend-val">$${Math.round(vals[i]).toLocaleString()}</span>
      <span class="legend-pct">${total ? Math.round(vals[i]/total*100) : 0}%</span>
    </div>`).join('');

  // Budget insights
  const insights = breakdown.saving_tips || [
    '🏠 Book accommodation 2–3 weeks early for 20–30% savings.',
    '🍜 Eat where locals eat — half the price, double the flavour.',
    '🚌 Use public transport instead of taxis to cut transport costs.',
  ];
  document.getElementById('budget-insights').innerHTML = insights.map(t => `<div class="insight-item">${t}</div>`).join('');

  // Update remaining
  updateRemaining();
}

function drawDonut(canvasId, colors, values) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const cx = canvas.width / 2, cy = canvas.height / 2, R = 100, r = 65;
  const total = values.reduce((a, b) => a + b, 0) || 1;

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  let angle = -Math.PI / 2;
  values.forEach((val, i) => {
    const sweep = (val / total) * Math.PI * 2;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, R, angle, angle + sweep);
    ctx.closePath();
    ctx.fillStyle = colors[i];
    ctx.fill();
    angle += sweep;
  });
  // Cutout
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--surface').trim() || '#0d1626';
  ctx.fill();
}

// ══════════════════════════════════════════════
//  EXPENSES
// ══════════════════════════════════════════════
async function loadExpenses(tripId) {
  if (!tripId) return;
  try {
    const data = await apiFetch(`/api/expenses/trip/${tripId}`);
    state.expenses = data.expenses || [];
    renderExpenseList();
    updateRemaining();
  } catch {}
}

async function addExpense() {
  if (!state.currentTripId) { alert('Generate a trip first!'); return; }
  const cat    = document.getElementById('exp-category').value;
  const amount = parseFloat(document.getElementById('exp-amount').value);
  const desc   = document.getElementById('exp-desc').value.trim();
  if (!amount || !desc) { alert('Enter amount and description'); return; }

  try {
    const exp = await apiFetch('/api/expenses/', 'POST', {
      trip_id: state.currentTripId,
      category: cat,
      amount: amount,
      description: desc,
    });
    state.expenses.push(exp);
    renderExpenseList();
    updateRemaining();
    document.getElementById('exp-amount').value = '';
    document.getElementById('exp-desc').value   = '';

  } catch (e) { alert('Failed: ' + e.message); }
}

async function deleteExpense(id) {
  try {
    await apiFetch(`/api/expenses/${id}`, 'DELETE');
    state.expenses = state.expenses.filter(e => e.id !== id);
    renderExpenseList();
    updateRemaining();
  } catch {}
}

function renderExpenseList() {
  const catEmoji = { food:'🍜', transport:'🚗', accommodation:'🏨', activities:'🎭', shopping:'🛍️', misc:'📦' };
  document.getElementById('expense-list').innerHTML = state.expenses.map(e => `
    <div class="expense-item">
      <span class="exp-cat">${catEmoji[e.category] || '💰'}</span>
      <span class="exp-desc">${e.description}</span>
      <span class="exp-amt">$${parseFloat(e.amount).toFixed(2)}</span>
      <button class="exp-del" onclick="deleteExpense(${e.id})">✕</button>
    </div>`).join('') || '<div style="color:var(--muted);font-size:.8rem;padding:8px">No expenses yet.</div>';
}

function updateRemaining() {
  const totalSpent = state.expenses.reduce((a, e) => a + parseFloat(e.amount), 0);
  const remaining  = state.budget - totalSpent;
  document.getElementById('total-spent').textContent = '$' + totalSpent.toFixed(2);
  const remEl = document.getElementById('remaining');
  remEl.textContent = '$' + remaining.toFixed(2);
  remEl.className   = remaining >= 0 ? 'green' : 'red';

}

// ══════════════════════════════════════════════
//  PACKING LIST
// ══════════════════════════════════════════════
async function renderPacking(packingList = {}) {
  const icons = { clothes:'👔', electronics:'📱', documents:'📄', medicines:'💊', toiletries:'🧴', accessories:'🎒', destination_specific:'🌍' };
  const grid  = document.getElementById('packing-grid');
  const cats  = Object.keys(packingList).filter(k => packingList[k]?.length);

  if (!cats.length) { grid.innerHTML = '<div class="empty-state">No packing data.</div>'; return; }

  // Load saved packing state from DB if we have a current trip
  let savedStatus = {};
  if (state.currentTripId) {
    try {
      savedStatus = await apiFetch(`/api/trips/${state.currentTripId}/packing`);
    } catch {}
  }
  // Merge DB state into in-memory state
  state.packingStatus = { ...savedStatus };

  grid.innerHTML = cats.map(cat => {
    const items = packingList[cat] || [];
    return `
      <div class="packing-category">
        <div class="pack-cat-header">
          <span>${icons[cat] || '📦'} ${cat.charAt(0).toUpperCase() + cat.slice(1).replace('_', ' ')}</span>
          <span class="pack-count" id="cnt-${cat}">0/${items.length}</span>
        </div>
        <div class="pack-items" id="items-${cat}">
          ${items.map((item, i) => {
            const key = `${cat}-${item}`;
            const isPacked = savedStatus[key] === true;
            return `
            <label class="pack-item${isPacked ? ' packed' : ''}" id="pack-${cat}-${i}">
              <input type="checkbox" ${isPacked ? 'checked' : ''} onchange="updatePacking('${cat}',${i},'${escHtml(item)}',this.checked)">
              ${escHtml(item)}
            </label>`;
          }).join('')}
        </div>
      </div>`;
  }).join('');

  // Recalculate counts and progress bar after restoring states
  cats.forEach(cat => {
    const allInCat  = document.querySelectorAll(`#items-${cat} input`);
    const doneInCat = document.querySelectorAll(`#items-${cat} input:checked`);
    const cntEl = document.getElementById(`cnt-${cat}`);
    if (cntEl) cntEl.textContent = `${doneInCat.length}/${allInCat.length}`;
  });
  const total = document.querySelectorAll('.pack-item input').length;
  const done  = document.querySelectorAll('.pack-item input:checked').length;
  const pct   = total ? Math.round(done / total * 100) : 0;
  document.getElementById('packing-fill').style.width = pct + '%';
  document.getElementById('packing-pct').textContent  = pct + '% packed';
}

async function updatePacking(cat, idx, item, checked) {
  const key = `${cat}-${item}`;
  state.packingStatus[key] = checked;

  // Toggle visual
  document.getElementById(`pack-${cat}-${idx}`)?.classList.toggle('packed', checked);

  // Update count
  const allInCat = document.querySelectorAll(`#items-${cat} input`);
  const doneInCat = document.querySelectorAll(`#items-${cat} input:checked`);
  document.getElementById(`cnt-${cat}`).textContent = `${doneInCat.length}/${allInCat.length}`;

  // Overall progress
  const total = document.querySelectorAll('.pack-item input').length;
  const done  = document.querySelectorAll('.pack-item input:checked').length;
  const pct   = total ? Math.round(done / total * 100) : 0;
  document.getElementById('packing-fill').style.width = pct + '%';
  document.getElementById('packing-pct').textContent  = pct + '% packed';

  // Persist to DB
  if (state.currentTripId) {
    try {
      await apiFetch(
        `/api/trips/${state.currentTripId}/packing?item_category=${encodeURIComponent(cat)}&item_name=${encodeURIComponent(item)}&is_packed=${checked}`,
        'PATCH'
      );
    } catch (e) {
      console.warn('Failed to save packing state:', e.message);
    }
  }
}

function printPacking() {
  const packed   = document.getElementById('packing-grid').innerText;
  const win = window.open('', '_blank');
  win.document.write(`<html><head><title>Packing List</title></head><body><pre style="font-family:sans-serif">${packed}</pre></body></html>`);
  win.print();
}

// ══════════════════════════════════════════════
//  FOOD PANEL
// ══════════════════════════════════════════════

function renderFoodSkeleton(destination) {
  document.getElementById('food-grid').innerHTML = `
    <div class="food-loading-banner">
      <div class="food-loading-spinner"></div>
      <div>
        <div class="food-loading-title">🍜 Discovering local food in ${escHtml(destination)}…</div>
        <div class="food-loading-sub">Our AI food agent is finding famous dishes and where to try them. This takes a few seconds.</div>
      </div>
    </div>
    ${[1,2,3,4].map(() => `
      <div class="food-card food-skeleton">
        <div class="skel-line skel-title"></div>
        <div class="skel-line skel-desc"></div>
        <div class="skel-line skel-desc short"></div>
        <div class="skel-tags">
          <div class="skel-tag"></div><div class="skel-tag"></div><div class="skel-tag"></div>
        </div>
      </div>`).join('')}`;
}

async function fetchAndRenderFood(destination, country, tripId) {
  try {
    const res = await apiFetch(
      `/api/ai/food-search?destination=${encodeURIComponent(destination)}&country=${encodeURIComponent(country || '')}`
    );
    const foods = res.foods || [];
    if (foods.length) {
      renderFood(foods);
      // Persist to DB so next load is instant
      if (tripId) {
        try {
          await apiFetch(`/api/trips/${tripId}/save-food`, 'POST', { food_recommendations: foods });
        } catch {} // non-critical
      }
    } else {
      document.getElementById('food-grid').innerHTML =
        '<div class="empty-state">🍜 No food data found. Try regenerating the trip.</div>';
    }
  } catch (e) {
    document.getElementById('food-grid').innerHTML =
      `<div class="empty-state">⚠️ Could not load food data: ${escHtml(e.message)}</div>`;
  }
}

function renderFood(foods = []) {
  if (!foods.length) return;
  document.getElementById('food-grid').innerHTML = foods.map(f => {
    return `
    <div class="food-card">
      <div class="food-name">${escHtml(f.name || '')}</div>
      <div class="food-desc">${escHtml(f.description || '')}</div>
      <div class="food-meta">
        ${f.must_try    ? '<span class="food-tag must">\u2b50 Must Try</span>' : ''}
        ${f.vegetarian  ? '<span class="food-tag veg">🌿 Vegetarian</span>' : ''}
        ${f.price_range ? `<span class="food-tag price">${escHtml(f.price_range)}</span>` : ''}
      </div>
      ${f.where_to_try ? `<div class="food-location-text" style="margin-top:10px;padding-top:10px;border-top:1px solid rgba(255,255,255,0.06);font-size:0.78rem;color:var(--muted)">📍 ${escHtml(f.where_to_try)}</div>` : ''}
    </div>`;
  }).join('');
}


// ══════════════════════════════════════════════
//  SAVED TRIPS
// ══════════════════════════════════════════════
// ══════════════════════════════════════════════
//  RECENTLY CREATED TRIP PLANS (public showcase)
// ══════════════════════════════════════════════
async function loadRecentTrips() {
  try {
    const trips = await apiFetch('/api/trips/recent');
    const section = document.getElementById('recent-trips-section');
    const grid    = document.getElementById('recent-trips-grid');

    if (!trips || !trips.length) return; // hide section if DB is empty
    section.style.display = 'block';

    const currentUserId = user.id;

    grid.innerHTML = trips.map(t => {
      const daysLabel  = t.duration_days ? `${t.duration_days} day${t.duration_days > 1 ? 's' : ''}` : '';
      const styleLabel = t.travel_style  ? t.travel_style.charAt(0).toUpperCase() + t.travel_style.slice(1) : '';
      const country    = t.country       ? escHtml(t.country) : '';
      const title      = escHtml(t.title || `${daysLabel} in ${t.destination}`);
      const imgUrl     = escHtml(t.cover_image_url || '');
      // If the trip belongs to the current user, load it in owner mode; otherwise read-only public mode
      const isOwner    = t.user_id && t.user_id === currentUserId;
      const clickFn    = isOwner ? `loadExistingTrip(${t.id})` : `loadPublicTrip(${t.id})`;

      return `
        <div class="recent-trip-card" onclick="${clickFn}" title="View ${title}">
          <div class="recent-trip-img-wrap">
            <img class="recent-trip-img" src="${imgUrl}" alt="${title}" loading="lazy"
                 onerror="this.parentElement.style.background='var(--surface2)'">
            ${daysLabel ? `<span class="recent-trip-badge">${daysLabel}</span>` : ''}

          </div>
          <div class="recent-trip-info">
            <div class="recent-trip-name">${title}</div>
            <div class="recent-trip-meta">
              ${country ? `<span class="recent-trip-tag">${country}</span>` : ''}
              ${styleLabel ? `<span class="recent-trip-tag recent-trip-tag--style">${styleLabel}</span>` : ''}
            </div>
          </div>
        </div>`;
    }).join('');
  } catch (e) {
    // Silently fail — this is a non-critical showcase section
    console.warn('Could not load recent trips:', e.message);
  }
}

async function loadSavedTrips() {
  try {
    const trips = await apiFetch('/api/trips/');
    const grid  = document.getElementById('saved-grid');
    if (!trips.length) { grid.innerHTML = '<div class="empty-state">❤️ Your saved trips will appear here.</div>'; return; }

    grid.innerHTML = trips.map(t => `
      <div class="saved-card" onclick="loadExistingTrip(${t.id})">
        <div class="saved-dest">✈️ ${t.destination}</div>
        <div class="saved-meta">${t.country} · ${t.duration_days} days · $${parseFloat(t.budget||0).toLocaleString()}</div>
        <div class="saved-tags">
          <span class="saved-tag">${t.travel_style || 'balanced'}</span>
          <span class="saved-tag">${t.status || 'planned'}</span>
          <span class="saved-tag">${new Date(t.created_at).toLocaleDateString()}</span>
        </div>
        <div class="saved-actions">
          <button class="btn-sm" onclick="event.stopPropagation();deleteSavedTrip(${t.id})">🗑️ Delete</button>
        </div>
      </div>`).join('');
  } catch {}
}

async function loadExistingTrip(tripId) {
  try {
    const trip = await apiFetch(`/api/trips/${tripId}`);
    state.readOnly      = false;  // owner — full edit access
    state.currentTripId = tripId;
    state.currentTrip   = trip;
    _hideReadOnlyBanner();
    state.budget        = parseFloat(trip.budget || 1000);

    // Rebuild booking URLs from stored trip fields (stateless — no API needed)
    const rebuildFlightUrl = buildGoogleFlightsUrl(
      trip.destination   || '',
      trip.start_date    || null,
      trip.duration_days || null,
    );
    const rebuildHotelUrl = buildGoogleHotelsUrl(
      trip.destination   || '',
      trip.start_date    || null,
      trip.duration_days || null,
    );
    state.flightBookingUrl = rebuildFlightUrl;
    state.hotelBookingUrl  = rebuildHotelUrl;

    // Render from stored data — pass cover_image_url so hero uses DB cache, zero Unsplash call
    if (trip.itinerary) renderItinerary({
      itinerary:          trip.itinerary,
      trip_id:            tripId,
      cover_image_url:    trip.cover_image_url || null,
      destination:        trip.destination,
      country:            trip.country,
      flight_booking_url: rebuildFlightUrl,
      hotel_booking_url:  rebuildHotelUrl,
    });
    if (trip.packing_list) renderPacking(trip.packing_list);

    // Render budget — breakdown is stored inside itinerary JSONB, with trip.budget as total
    const budgetBreakdown = (trip.itinerary && trip.itinerary.budget_breakdown) || {};
    renderBudget(budgetBreakdown, parseFloat(trip.budget || 1000));

    await loadExpenses(tripId);

    // Food: load from DB if saved, else fetch fresh in background
    const savedFoods = trip.food_recommendations;
    if (savedFoods && Array.isArray(savedFoods) && savedFoods.length > 0) {
      renderFood(savedFoods);
    } else {
      // Show skeleton while fetching
      renderFoodSkeleton(trip.destination || 'your destination');
      fetchAndRenderFood(trip.destination || '', trip.country || '', tripId);
    }

    // Navigate to itinerary
    document.querySelectorAll('.nav-item')[1].click();
  } catch (e) { alert('Could not load trip: ' + e.message); }
}

async function loadPublicTrip(tripId) {
  try {
    // Use the public endpoint — no ownership check
    const res = await fetch(`${API}/api/trips/${tripId}/public`, {
      headers: { 'Authorization': `Bearer ${token}` }
    });
    const trip = await res.json();
    if (!res.ok) throw new Error(trip.detail || 'Could not load trip');

    // Mark as read-only so all edit controls are hidden
    state.readOnly      = true;
    state.currentTripId = tripId;
    state.currentTrip   = trip;
    state.budget        = parseFloat(trip.budget || 1000);

    const rebuildFlightUrl = buildGoogleFlightsUrl(trip.destination || '', trip.start_date || null, trip.duration_days || null);
    const rebuildHotelUrl  = buildGoogleHotelsUrl(trip.destination  || '', trip.start_date || null, trip.duration_days || null);
    state.flightBookingUrl = rebuildFlightUrl;
    state.hotelBookingUrl  = rebuildHotelUrl;

    if (trip.itinerary) renderItinerary({
      itinerary:          trip.itinerary,
      trip_id:            tripId,
      cover_image_url:    trip.cover_image_url || null,
      destination:        trip.destination,
      country:            trip.country,
      flight_booking_url: rebuildFlightUrl,
      hotel_booking_url:  rebuildHotelUrl,
    });
    if (trip.packing_list) renderPacking(trip.packing_list);

    const budgetBreakdown = (trip.itinerary && trip.itinerary.budget_breakdown) || {};
    renderBudget(budgetBreakdown, parseFloat(trip.budget || 1000));

    // Food
    const savedFoods = trip.food_recommendations;
    if (savedFoods && Array.isArray(savedFoods) && savedFoods.length > 0) {
      renderFood(savedFoods);
    } else {
      renderFoodSkeleton(trip.destination || 'your destination');
      fetchAndRenderFood(trip.destination || '', trip.country || '', tripId);
    }

    // Show read-only banner and navigate to itinerary
    _showReadOnlyBanner(trip.destination);
    document.querySelectorAll('.nav-item')[1].click();
  } catch (e) {
    alert('Could not load trip: ' + e.message);
  }
}

function _showReadOnlyBanner(destination) {
  let banner = document.getElementById('readonly-banner');
  if (!banner) {
    banner = document.createElement('div');
    banner.id = 'readonly-banner';
    banner.style.cssText = `
      background: rgba(124,106,247,0.15);
      border: 1px solid rgba(124,106,247,0.4);
      border-radius: 10px;
      padding: 10px 16px;
      margin-bottom: 14px;
      font-size: 0.85rem;
      color: #b8a8ff;
      display: flex;
      align-items: center;
      gap: 10px;
    `;
    const itin = document.getElementById('panel-itinerary');
    itin.insertBefore(banner, itin.firstChild);
  }
  banner.innerHTML = `👁️ <strong>Viewing ${destination ? escHtml(destination) + ' trip' : 'shared trip'}</strong> — This is someone else's plan. You can explore it but cannot make changes. <a href="#" onclick="event.preventDefault();generateTrip && document.querySelectorAll('.nav-item')[0].click()" style="color:var(--accent);margin-left:6px">Plan your own →</a>`;
  banner.style.display = 'flex';
}

function _hideReadOnlyBanner() {
  const banner = document.getElementById('readonly-banner');
  if (banner) banner.style.display = 'none';
}

async function deleteSavedTrip(id) {
  if (!confirm('Delete this trip?')) return;
  try {
    await apiFetch(`/api/trips/${id}`, 'DELETE');
    loadSavedTrips();

  } catch {}
}

// ══════════════════════════════════════════════
//  AI CHAT (with Tavily live search)
// ══════════════════════════════════════════════
function toggleChat() {
  document.getElementById('chat-panel').classList.toggle('open');
}

function chatKeydown(e) { if (e.key === 'Enter') sendChat(); }

function sendQuick(msg) {
  document.getElementById('chat-input').value = msg;
  sendChat();
}

async function sendChat() {
  const input = document.getElementById('chat-input');
  const msg   = input.value.trim();
  if (!msg) return;
  input.value = '';

  appendChatMsg('user', msg);
  document.getElementById('chat-quick').style.display = 'none';

  // Typing indicator
  const typingId = appendTyping();

  try {
    const res = await apiFetch('/api/ai/chat', 'POST', {
      message: msg,
      trip_id: state.currentTripId,
      trip_context: state.currentTrip || {},
    });
    removeTyping(typingId);
    appendChatMsg('assistant', res.response);
  } catch (e) {
    removeTyping(typingId);
    appendChatMsg('assistant', '⚠️ Sorry, I had trouble connecting. Please try again.');
  }
}

function appendChatMsg(role, text) {
  const msgs = document.getElementById('chat-messages');
  const div  = document.createElement('div');
  div.className = `chat-msg ${role}`;
  div.innerHTML  = `<div class="msg-bubble">${text.replace(/\n/g,'<br>')}</div>`;
  msgs.appendChild(div);
  msgs.scrollTop = msgs.scrollHeight;
}

function appendTyping() {
  const msgs = document.getElementById('chat-messages');
  const id   = 'typing-' + Date.now();
  const div  = document.createElement('div');
  div.className = 'chat-msg assistant';
  div.id = id;
  div.innerHTML = `<div class="msg-bubble msg-typing"><div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div></div>`;
  msgs.appendChild(div);
  msgs.scrollTop = msgs.scrollHeight;
  return id;
}

function removeTyping(id) { document.getElementById(id)?.remove(); }

// ══════════════════════════════════════════════
//  LIVE SEARCH BAR (Tavily)
// ══════════════════════════════════════════════
let searchTimeout;
async function handleLiveSearch(e) {
  if (e.key !== 'Enter') return;
  const q    = document.getElementById('global-search').value.trim();
  if (!q) return;
  const dest = state.currentTrip?.destination || '';

  const dropdown = document.getElementById('search-dropdown');
  dropdown.classList.add('visible');
  dropdown.textContent = '⚡ Searching live…';

  try {
    const res = await apiFetch(`/api/ai/search?q=${encodeURIComponent(q)}&destination=${encodeURIComponent(dest)}`);
    dropdown.innerHTML = `<strong style="color:var(--accent);display:block;margin-bottom:6px">⚡ Live Result</strong>${res.answer.replace(/\n/g,'<br>')}`;
  } catch {
    dropdown.textContent = '⚠️ Search unavailable.';
  }

  // Close on outside click
  document.addEventListener('click', function close(ev) {
    if (!ev.target.closest('.live-search-wrap')) {
      dropdown.classList.remove('visible');
      document.removeEventListener('click', close);
    }
  });
}



// ══════════════════════════════════════════════
//  EXPORT PDF (browser print)
// ══════════════════════════════════════════════
function exportPDF() {
  window.print();
}

function shareTrip() {
  const url = window.location.href;
  navigator.clipboard.writeText(url);
}

// ══════════════════════════════════════════════
//  UTILS
// ══════════════════════════════════════════════
async function apiFetch(path, method = 'GET', body = null) {
  const opts = {
    method,
    headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
  };
  if (body) opts.body = JSON.stringify(body);
  const res  = await fetch(API + path, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || 'Request failed');
  return data;
}

function escHtml(str) {
  return String(str).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ── Google Flights deep-link builder (client-side mirror of backend helper) ──
function buildGoogleFlightsUrl(destination, startDate, durationDays) {
  if (!destination) return null;
  const dest = destination.trim().replace(/\s+/g, '+');
  let q = `Flights+to+${dest}`;
  if (startDate) {
    try {
      const dep = new Date(startDate);
      if (!isNaN(dep)) {
        const depStr = dep.toISOString().slice(0, 10);
        q += `+from+${depStr}`;
        if (durationDays && durationDays > 0) {
          const ret = new Date(dep);
          ret.setDate(ret.getDate() + Number(durationDays));
          q += `+return+${ret.toISOString().slice(0, 10)}`;
        }
      }
    } catch (_) { /* skip date params on any error */ }
  }
  return `https://www.google.com/travel/flights?q=${q}`;
}

// ── Google Hotels deep-link builder (client-side mirror of backend helper) ──
function buildGoogleHotelsUrl(destination, startDate, durationDays) {
  if (!destination) return null;
  const dest = destination.trim().replace(/\s+/g, '+');
  const q = `Hotels+in+${dest}`;
  const params = [`q=${q}`];
  if (startDate) {
    try {
      const checkin = new Date(startDate);
      if (!isNaN(checkin)) {
        params.push(`dates=${checkin.toISOString().slice(0, 10)}`);
        if (durationDays && durationDays > 0) {
          const checkout = new Date(checkin);
          checkout.setDate(checkout.getDate() + Number(durationDays));
          params.push(`dates2=${checkout.toISOString().slice(0, 10)}`);
        }
      }
    } catch (_) { /* skip date params on any error */ }
  }
  return `https://www.google.com/travel/search?${params.join('&')}`;
}