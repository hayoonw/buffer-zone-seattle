# PRD v2: ArriveWise (working title) — Seattle Transit Arrival-Risk Advisor

> **Hackathon project.** Event: **Claude Community x Tavily Build Day — Seattle**, Saturday, December 12, 2026 (ten U.S. cities, same challenge, same clock).
> **Challenge:** combine Claude's latest model with Tavily's search, extraction, and research to **turn a local problem into a working solution**.
> **Our track: "Ready for Anything"** — *up-to-date, city-wide information on weather, disasters and similar* (storms, wildfire smoke, outages, road closures).
> **Tavily guidance:** *"The best projects stack two or three of the Tavily skills."* We use Tavily **Search** and **Extract** for real. Entity-style merging and the since-last-check diff are **our own code, not Tavily skills** (Section 6).
> **Judging criteria:** (1) local impact, (2) it works, (3) real Claude + Tavily usage, (4) demo clarity.
> **Deadline: 1:00 PM PT submission.** Coding budget is about **1 hour 30 minutes**, then demo video, then submit. Submission format is **unconfirmed** — ask organizers; assume repo/app + short demo video.
> **Starter repo:** https://github.com/lakshyaag-tavily/tavily-hackathon-starter (Python/uv; includes `.agents/skills`, `CLAUDE.md`, `.mcp.json`, `quickstart/claude.py`, `IDEAS.md`).

## Instructions for Claude Code (read first)

1. Work inside a clone of the starter repo. Read `CLAUDE.md`, `AGENTS.md`, and `.agents/skills/` first for exact Tavily SDK usage. Do not guess parameter names.
2. Build the **thin vertical slice first**: input → Tavily search+extract → Claude → result card. Then add entity-style dedupe (our code), then the since-last-check diff (our code), then polish.
3. Secrets only in `.env` (never commit, never print): `TAVILY_API_KEY`, `ANTHROPIC_API_KEY`; optional `CLAUDE_MODEL` (default `claude-sonnet-5-5`), `USE_FIXTURES=1`.
4. Everything we show must trace to a Tavily-retrieved source URL. No invented route numbers, stations, phone numbers, or times.
5. Build **fixture/record mode** early (Section 10). It protects the demo recording.
6. If behind schedule, cut in the order given in Section 13. Never cut the core slice.

---

## 1. Problem

People in Seattle who take transit to something **at a fixed time** (flight, interview, class, appointment) face **uncertainty about what will disrupt the trip**, and often learn about it only after leaving. The relevant facts are published as text, scattered across agencies and pages: service alerts and delays, single-tracking, station closures and construction, elevator/escalator outages, events that crowd the system, and weather. Existing apps show arrivals and push line alerts; they do not turn the scattered context into **a decision for a specific person with a deadline: when to leave, how risky it is, and what to do if it goes wrong.**

## 2. Target user

**Primary:** Seattle transit riders who must arrive somewhere by a specific time. **Demo persona:** a UW graduate student going from the U District to **Sea-Tac Airport** for a flight.
**Option (not a separate product):** *access needs* chips (step-free/wheelchair, low vision, deaf/hard of hearing, stroller/luggage, low-stimulation) that change how the same alert is judged. An elevator outage is critical for a wheelchair user and irrelevant for a deaf rider.

**Track fit ("Ready for Anything"):** Transit disruptions are the city-wide hazards that most directly block a person's day, in the same family as storms and road closures. We include **weather, outages, road closures, and events** as risk categories inside the same pipeline (cheap, same search), so the track connection is visible. Pitch line: *"Ready for Anything — ready to get there on time."*

## 3. Why Seattle / local impact (verify before putting on slides)

- Seattle's 2024 transit commute share is **15.0%**, **21st** among U.S. cities of 100k+ (ACS 2024, B08301); SDOT's 2025 Traffic Report independently reports 15%.
- Among the Build Day cities, Seattle ranks **4th** for city-level transit commute share, behind **New York 48.7%, San Francisco 25.0%, Chicago 20.5%**; Miami 7.7%, Atlanta 5.7%. (The ten: Austin, San Francisco, New York, Miami, Houston, Atlanta, Chicago, Detroit, Seattle, Durham; some listings show Orange County instead of Houston.) Same order at metro level: NYC 27.2%, SF 10.9%, Chicago 9.0%, **Seattle 6.3% (7th of 57)**.
- Seattle is 8th nationally for job access by transit (UMN Access Across America 2024). King County Metro ridership grew **14%** in 2024.
- **Link expanded fast:** Lynnwood (Aug 2024), Redmond (May 2025), Federal Way (Dec 2025), **Crosslake Connection (Mar 28, 2026)**, the first light rail on a floating bridge. Link is now **63 miles, 50 stations**; April 2026 ridership rose **46%** to about 4.68M (about 155,840 daily boardings).
- Honest claims only: "top 4 of the 10 cities," never "highest." The 2024 share predates Federal Way and Crosslake. "More lines, transfers, and new riders mean more chances to hit a disruption you did not expect" is **our reasoning**, not a statistic.

## 4. Goals and non-goals

**Goals**
1. From **origin, destination, arrive-by time**, produce a **leave-by time** with confidence, **risks with source links**, and a **backup plan**.
2. Make the **Claude + Tavily pipeline visible** (live trace).
3. Be **honest**: never say "all clear."
4. Show **what changed since the last check** (our own snapshot diff, not a Tavily skill).
5. Run reliably for a 60–90 second demo.

**Non-goals:** real-time vehicle positions (not available via Tavily; other apps do this), a routing engine, fares, accounts, maps, mobile app, push notifications, multilingual UI. Research endpoint is skipped (too slow for this window).

## 5. Key product decisions

1. **Assumed route (editable).** Claude proposes the route at **line/station level** from origin and destination (demo: `1 Line, U District Station → Sea-Tac/Airport Station`), shown as chips labeled **"Assumed — edit if wrong."** The user can edit; edits re-run the check with `route_override`. This is how we scope alerts to the trip without a routing engine. Never invent stops or transfers; if unsure, say so in `gaps`.
2. **Baseline travel time:** optional "usual travel time (min)". If empty, Claude gives a rough estimate labeled **"estimate, unverified."** (Flighty's "When to Leave" also asks transit users for travel time manually.) Our value is the **buffer and the reasons**.
3. **Absence of evidence is not safety.** No alerts found → "No verified issues found. Still check live alerts before you leave."
4. **Freshness.** Many retrieved alerts are already **resolved**. Classify `active | resolved | planned | unknown` using "In effect" dates and published dates versus the trip date. Show "as of."
5. **Official sources first**, and label each source official/unofficial.
6. **Per-rider judgment** via access chips.

## 6. Tavily capabilities we use, and what is our own code

| Capability | How we use it | Visible in UI |
|---|---|---|
| **Tavily Search** | Parallel date-aware searches over official domains | Trace: queries with result counts |
| **Tavily Extract** | Full text of the top official pages (snippets miss station/time), the NWS forecast, and the 1 Line schedule page and timetable PDF | Trace: pages read, timetable step |
| **Our code (not Tavily): entity-style merge** | Claude turns messy pages into alert records; `app/entities.py` dedupes them by a two-part key (`line_or_station` + `type`) so the same outage found on several pages is one record with several sources | Trace: "merged duplicates N → M" (Our code) |
| **Our code (not Tavily): since-last-check diff** | Save a snapshot of alert records per trip key; on **Re-check**, diff against the last snapshot → `NEW`, `RESOLVED`, `CHANGED`, `UNCHANGED` | "Since your last check (HH:MM)" row |

We do not use Tavily's entity, monitor, list, research, crawl or map features.

The diff is computed **in code**, not by Claude. Claude only explains it. Stretch: auto re-check every few minutes with a live badge.

## 7. Data sources (verified Dec 12, 2026 via Tavily)

| Source | Finding | Use |
|---|---|---|
| **Sound Transit** `soundtransit.org` | Works well. Elevator outages ("unavailable until further notice"), "Resolved" notices, signal/power issues, with "In effect" dates. Some hits are aggregate "Service alerts" pages. | **Core** |
| **Events** | Open-web news search is noisy. `climatepledgearena.com` event listing worked. | Use `include_domains` for venues; test Lumen Field and T-Mobile Park |
| **Weather** | Not yet tested | Search `weather.gov` (NWS Seattle) |
| **King County Metro** `kingcounty.gov` | Domain-filtered search returned 0. Extract of `https://kingcounty.gov/en/dept/metro/rider-tools/service-advisories` worked but returned only "No alerts found!" (unclear if accurate or dynamic). RSS extract failed. Alerts also go out via `content.govdelivery.com`. | **Stretch**; if empty, add "Metro bus advisories not verified" to `gaps` |
| **SDOT** `seattle.gov` | 0 results with news filter | Optional; try `topic: general` |

**Tavily calls** (use the `tavily-python` SDK; confirm exact signatures in `.agents/skills`): `search(query, topic, time_range, include_domains, max_results, search_depth)` and `extract(urls, format="text")`. Run searches in parallel; a failed search must not fail the request. Dedupe by URL; keep about 10 results; Extract at most 3 official URLs; truncate each page to about 3,500 characters.

**Query templates** (fill with route/date): (1) `Sound Transit Link light rail service alert closure {date}` news/week official; (2) `elevator out of service station alert {stations}` general/month official; (3) `Seattle events {date} Climate Pledge Arena Lumen Field T-Mobile Park transit crowds` news/week; (4) `National Weather Service Seattle forecast alert {date}` `weather.gov`; (5) stretch: Extract Metro advisories page.

## 8. Claude's role

Claude is the reasoning layer: (1) propose the **assumed route**; (2) **extract and structure** alert entities from messy text; (3) **classify** active vs resolved vs planned; (4) **judge impact** for this route and these access needs; (5) **set the buffer and confidence**; (6) flag **stale, conflicting, or missing** evidence; (7) write a plain-language plan and backup, marking any unsourced alternative `unverified`.

**System prompt rules:** use ONLY provided evidence; every risk cites an `evidence_id` and URL; never say "all clear"; separate active from resolved by comparing dates to the trip date; do not invent route numbers, phone numbers, or station facts; keep to station/line level; respond in the requested language (default English).

**Output JSON (Claude returns JSON only):**
```json
{
  "assumed_route": {"summary": "1 Line, U District → Sea-Tac/Airport", "lines": ["1 Line"], "stations": ["U District", "SeaTac/Airport"], "is_assumed": true},
  "status": "no_verified_issues" | "caution" | "avoid",
  "headline": "string",
  "leave_by": {"time": "HH:MM", "buffer_minutes": 0, "baseline_minutes": 0, "baseline_is_estimate": true, "confidence": "high|medium|low", "reason": "one line"},
  "entities": [{
    "key": "line_or_station|type",
    "type": "elevator_outage|closure|detour|schedule_change|delay|event_crowding|weather|outage|other",
    "where": "string", "state": "active|resolved|planned|unknown",
    "in_effect": "string|null", "on_your_route": true,
    "impact_for_rider": "string", "severity": "high|medium|low",
    "evidence_ids": [1], "source_urls": ["string"], "as_of": "string|null",
    "confidence": "high|medium|low"
  }],
  "plan": ["string"], "backup": ["string (mark unverified if unsourced)"], "gaps": ["string"]
}
```
Code (not Claude) adds `changes_since_last` = `{checked_at, new:[], resolved:[], changed:[], unchanged_count}`. UI labels: `no_verified_issues` → "No verified issues found"; `caution` → "Caution"; `avoid` → "Avoid / re-plan."

## 9. Design: patterns borrowed from existing apps

Patterns come from published descriptions of these products; use them as inspiration, do not copy branding.

| Pattern | Borrowed from | How we use it |
|---|---|---|
| **Hero departure time + a timeline of the trip** | Flighty "When to Leave" | Huge "Leave by 11:25 AM"; below it a horizontal **timeline bar**: Leave → Ride (usual time) → **Buffer (highlighted)** → Arrive-by |
| **Two-step urgency** ("leave soon" then "time to leave") | Flighty | Small countdown line: "Leave in 1h 12m." Re-check button wording: "Re-check before you go" |
| **Severity colors + short labels** (red/yellow/green) | Moovit | Status chip and risk chips with **icon + text**, never color alone |
| **Line badges and "affects your commute" relevance** | Transit app | Rounded pill with line name (`1 Line`) on every risk; tag **"On your route"** / **"Not on your route"** |
| **Restraint: only what matters** | Citymapper "commute only"; Transit "custom hours" | Show at most **3 risks**; the rest under "2 more minor/not on your route" (collapsed) |
| **Trip recovery** | Moovit | A distinct **"If it goes wrong"** section for backup steps |
| **Interpretable rationale** | ORBIT (IJCAI 2026) | One-line **"Why this time"** under the hero |
| **Change since last look** | Our own snapshot diff (not a Tavily skill) | **"Since your last check (HH:MM)"** with NEW / RESOLVED chips |

### Visual spec
- **Layout:** single centered column, max width about 720px. Two states: input card on top; result below. Mobile-first, readable when screen-recorded (body 16–18px, hero 48–64px).
- **Tokens:** neutral background (`#F7F8FA`), card white, text `#111827`, muted `#4B5563`. Semantic: OK/clear green, caution amber, avoid red, accent blue; every text/background pair must meet **WCAG AA 4.5:1**. System font stack; tabular numerals for times.
- **Status chip** (top of result): icon + label + one-sentence headline.
- **Risk card:** left severity bar, line badge, state chip (`Active` / `Resolved` / `Planned`), "On your route" tag, one-line impact for this rider, "as of" time, **source chip** (domain + "Official" tag, links out).
- **Access needs:** toggle **chips** (not checkboxes). Changing a chip re-runs only the Claude judgment on cached evidence (fast, no new Tavily calls) — this is the demo's "aha" moment.
- **Assumed route:** chips row `1 Line · U District → SeaTac/Airport  [Edit]`, labeled "Assumed — edit if wrong."
- **Trace panel ("How we checked"):** stepper list, expanded while running, collapsed after: `✓ Searched Sound Transit alerts (3 results)` → `✓ Read 3 official pages` → `✓ Found 7 alerts, merged to 5` → `✓ Compared with last check` → `✓ Judged for your trip`. Show real queries and URLs on expand.
- **States:** loading (stepper animates), empty ("No verified issues found. Still check live alerts."), error (friendly, with "Use cached evidence" if fixtures exist), cached notice ("Using evidence captured at HH:MM").
- **Accessibility:** semantic HTML, labels, visible focus, `aria-live="polite"` for results, respects `prefers-reduced-motion`, keyboard-operable chips.

### Wireframe
```
ArriveWise · Seattle                                   [Try the demo trip]
┌─────────────────────────────────────────────────────────────────────┐
│ From [U District Station ]  To [Sea-Tac Airport      ]  Arrive by [3:30 PM] │
│ Usual trip (min) [   ]   Access: (Step-free) (Low vision) (Deaf/HoH) (Luggage) │
│ Assumed route: 1 Line · U District → SeaTac/Airport  [Edit]                  │
│                                          [ Check my trip ]                   │
└─────────────────────────────────────────────────────────────────────┘
▸ How we checked  ✓ Searched ✓ Read 3 official pages ✓ 7 alerts → 5 ✓ Judged

 ⚠ CAUTION — An elevator you may need is out of service.
        Leave by  1:55 PM      (usual 45 min + 25 min buffer · confidence: medium)
  Why this time: Elevator outage at an intermediate station; Link runs every few minutes.
  ├ Leave ──── Ride 45m ───────── Buffer 25m ──┤ Arrive 3:30
 Since your last check (1:41 PM):  NEW 1   RESOLVED 1
 ┌ [1 Line] Elevator unavailable · U District   Active · On your route · HIGH ┐
 │ Impact for you (step-free): can't use that elevator.  as of Dec 8 · [soundtransit.org · Official] │
 └──────────────────────────────────────────────────────────────────────┘
 (+ up to 2 more risks)  ·  2 more minor / not on your route ▸
 If it goes wrong:  1. …   2. … (unverified)
 Not verified: Metro bus advisories.            [ Re-check before you go ]
```

## 10. Reliability: fixture / record mode (build early)

The demo is recorded, so determinism beats liveness.
- Live success → **save evidence + entities** to `fixtures/{trip_hash}.json`.
- `USE_FIXTURES=1` → skip Tavily, load the latest fixture; Claude still runs.
- Tavily failure/timeout → fall back to the fixture and show **"Using evidence captured at HH:MM."** Be transparent in the video if fixtures were used.
- Snapshots for the since-your-last-check diff go to `snapshots/{trip_hash}.json`.

## 11. Technical architecture

- **Stack:** Python + `uv` (from starter), **FastAPI** (`uv add fastapi uvicorn`), `tavily-python`, `anthropic`. One static HTML file with vanilla JS and hand-written CSS (no build step). Run: `uv run uvicorn app.main:app --reload`.
- **Files:** `app/main.py` (routes, SSE), `app/tavily_tools.py` (search/extract wrappers, parallel, dedupe), `app/entities.py` (entity merge, dedupe key), `app/monitor.py` (snapshot + diff), `app/advise.py` (Claude prompt, JSON parse/validate, retry once), `app/fixtures.py`, `static/index.html`, `fixtures/`, `snapshots/`.
- **API:** `POST /api/advise` → **SSE stream** of trace events (`searching`, `reading`, `entities`, `diff`, `judging`) then the final JSON. `POST /api/rejudge` (same evidence, new access chips/route) for instant toggling. Cache evidence per trip key in memory.
- **Model:** `CLAUDE_MODEL` default `claude-sonnet-5-5`. Validate JSON defensively (first `{` to last `}`); retry once.

## 12. Demo plan (60–90 seconds, airport)

Use a real, current trip; **check live alerts right before recording.**
1. (0:00–0:10) "Transit apps show arrivals. They don't read the alerts, closures, and events that decide whether you make your flight."
2. (0:10–0:25) Click **Try the demo trip**: U District → Sea-Tac, arrive by a time about 3 hours out. Point out **Assumed route**.
3. (0:25–0:50) Watch the **trace**: Tavily searches official pages, extracts full text, Claude structures and merges alerts.
4. (0:50–1:10) Result: **Leave by**, why, risk cards with official source links, "If it goes wrong."
5. (1:10–1:25) Toggle **Step-free**: same evidence, severity rises. Then **Re-check**: "Since your last check."
6. (1:25–1:30) Impact: "Seattle is top 4 of the ten Build Day cities for transit commuting, and Link just grew to 63 miles and 50 stations. More lines, more transfers, more surprises."

If no active alert exists today, use fixture mode and **say so in the video.** A resolved alert presented as active weakens the demo.

## 13. Build order and time budget (about 1h30m)

| Step | Time | Done when |
|---|---|---|
| 1. Clone starter, `uv sync`, `.env`, smoke test; add FastAPI | 10 min | A Tavily search returns Sound Transit results |
| 2. `tavily_tools.py` + evidence assembly + fixture save | 15 min | Evidence JSON saved |
| 3. `advise.py`: entities + judgment + assumed route | 20 min | Valid schema JSON for demo trip |
| 4. API + SSE trace + `/api/rejudge` | 10 min | `curl` shows streamed steps |
| 5. UI per Section 9 | 25 min | Full flow in browser |
| 6. Monitor snapshot + diff, fixture mode, error states | 10 min | Re-check shows NEW/RESOLVED |
| 7. Polish, demo rehearsal x3 | remaining | Clean run, 3 times |

**Hard stop for coding: 11:55 AM PT.** Cut order if behind: access chips re-judge → streaming (use post-hoc trace) → weather → events → monitor diff. **Never cut:** Sound Transit evidence, Claude judgment, source links, honest "no verified issues," assumed route.

## 14. Acceptance criteria

- [ ] Demo trip returns a valid result in **under 30 seconds** live (instant from fixture).
- [ ] Every risk has a working **source link**; official sources labeled.
- [ ] Never says "all clear"; empty evidence shows the "no verified issues + check live alerts" state.
- [ ] Resolved alerts are not shown as active.
- [ ] Trace shows real Tavily queries and URLs; **Tavily Search and Extract** steps are visible, and the entity-style merge and the diff appear as "Our code" steps.
- [ ] Assumed route is shown and editable.
- [ ] Toggling an access chip changes severity/plan for the same evidence.
- [ ] Re-check shows NEW/RESOLVED/UNCHANGED correctly against the saved snapshot.
- [ ] Fixture mode works without calling Tavily.
- [ ] No API keys in the repo, client code, or logs.

## 15. Risks and mitigations

| Risk | Mitigation |
|---|---|
| No active alert at recording time | Check beforehand; fixture mode and disclose |
| Retrieved pages are resolved or aggregate | Extract official pages; Claude classifies state |
| Wrong assumed route | Show it; editable; list uncertainty in `gaps` |
| Metro data unreliable | Stretch only; list in `gaps` |
| Invalid JSON from Claude | Defensive parsing + one retry |
| Latency | Parallel searches, `basic` depth, truncate text, cap results |
| Overclaiming Seattle stats | "Top 4 of 10," never "highest" |
| Users rely on advice | Always show gaps and "check live alerts"; no guarantees |

## 16. Sources

- Event: https://www.geekwire.com/calendar-event/seattle-claude-community-x-tavily-build-day/ · Starter and `IDEAS.md`: https://github.com/lakshyaag-tavily/tavily-hackathon-starter
- Seattle commute (SDOT 2025 Traffic Report): https://www.seattle.gov/documents/Departments/SDOT/About/DocumentLibrary/Reports/2025_Traffic_Report.pdf
- City ranking (ACS 2024, secondary; verify at data.census.gov): https://en.wikipedia.org/wiki/List_of_U.S._cities_with_high_transit_ridership
- Metro-level share: https://www.newgeography.com/content/008668-annual-us-report-means-work-access · Job access: https://access.umn.edu/ao-research/aaa/transit/2024
- Metro ridership growth: https://www.metro-magazine.com/news/aptas-transit-wrapped-names-agencies-with-top-ridership-gains
- Crosslake / Link size: https://soundtransit.org/get-to-know-us/news-events/news-releases/link-light-rail-opens-across-lake-washington · Link ridership: https://seattletransitblog.com/2026/06/05/link-ridership-soars-46-after-crosslake-connection-opening/
- Design references: Flighty "When to Leave" https://traveltomorrow.com/flightys-new-feature-tells-travellers-when-to-leave-for-the-airport/ · Moovit https://moovit.com/blog/service-alert-notifications/ and https://moovit.com/?p=32134 · Transit https://transitapp.com/whatsnew/custom-hours · Citymapper https://content.citymapper.com/news/858/disruption-notification-for-septa · ORBIT https://www.ijcai.org/proceedings/2026/971
- Sound Transit alerts: https://www.soundtransit.org/ride-with-us/service-alerts · Alerts in trip-planner apps: https://www.soundtransit.org/blog/platform/more-ways-to-get-sound-transit-rider-alerts · Metro advisories: https://kingcounty.gov/en/dept/metro/rider-tools/service-advisories

## 17. Open questions (do not block the build)

1. Exact submission format; is deployment required, or is local run plus video enough?
2. Which venue and weather domains return clean results via Tavily (test in the first 15 minutes)?
3. Does the Sea-Tac demo route need a transfer (e.g., none on 1 Line)? Confirm from live Sound Transit pages.
