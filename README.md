# Buffer Zone

**Fewer surprises on the way.** For Seattle's Link light rail: how much extra time to allow between two stations, with sources.

Built for the Claude Community x Tavily Build Day (Seattle), "Ready for Anything" track.

You pick two 1 Line stations, an arrive-by date and time, and any access needs (step-free, luggage/stroller, low vision, and so on). Buffer Zone reads live public information and answers: **add N minutes**, which train to take, and why. Every added minute is tied to a cited source link. If nothing verified applies, it says "No extra buffer" and never "all clear".

## How it uses Claude

- Reads the retrieved page text and turns it into structured alerts (elevator outages, closures, events, rain forecasts).
- Judges each alert for this rider (for example, an elevator outage matters at your boarding station only if you need step-free access) and estimates minutes.
- Writes the plan and "Plan B" text.
- Our code then enforces the rules: no minutes without a cited source, the elevator rule, the event-crowding rule, and the rain rule (NWS forecast of at least 60% in the walk/board window). Default model is `claude-sonnet-5-5`; set `CLAUDE_MODEL` to change it.

## How it uses Tavily

Only two Tavily API calls are used:

- **Search** (`app/tavily_tools.py`): seven date-aware queries per run over official domains (Sound Transit alerts and elevator outages, National Weather Service, and Seahawks / Kraken / Seattle Center / T-Mobile Park events).
- **Extract** (`app/tavily_tools.py`): the full text of the official pages those searches find, the NWS forecast, and Sound Transit's 1 Line schedule page and timetable PDF (real weekday, Saturday and Sunday departure times when the stations are covered).

**Our own code, not Tavily skills:** the entity-style merging of duplicate alerts (`app/entities.py`), the "since your last check" diff (`app/monitor.py`), timetable parsing (`app/schedule.py`), and the fixture replay. We do not use Tavily's entity, monitor, list, research, crawl or map features.

The "How we checked" panel shows each step as it happens and labels what did the work: Tavily Search, Tavily Extract, Claude, or Our code.

## Setup

You need [uv](https://docs.astral.sh/uv/), a [Tavily](https://app.tavily.com/) API key and an [Anthropic](https://console.anthropic.com/) API key.

```bash
uv sync
cp .env.example .env          # then add TAVILY_API_KEY and ANTHROPIC_API_KEY
uv run uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000

Never commit `.env`. It is git-ignored.

## Fixture mode

Every live run records its evidence in `fixtures/` (per trip and arrive-by date, evidence only, no keys). With `USE_FIXTURES=1` the app skips Tavily and replays the recording, and Claude still runs. The page labels the result "recorded data". The app also falls back to a recording if Tavily is unavailable, and reuses recorded event data if a live search finds no events for the date.

```bash
USE_FIXTURES=1 uv run uvicorn app.main:app --port 8000
```

## Limitations

- **Every minute is an estimate.** Ride time and departure times can be estimates too; the page says when a time is a timetable time and when it is not.
- **No real-time vehicle data.** It does not know about live delays or where a train is right now. Check live Sound Transit alerts before you leave.
- Only 1 Line stations are supported. King County Metro bus advisories are not checked.
- The Saturday and Sunday timetable covers key stops only; other stations get a labeled estimate. Holiday schedules are not handled.
- Rain comes from a forecast, not an observation, and only counts when the forecast covers your walk and boarding window.
- Results can vary between runs because the pages and search results change.
- A snapshot is kept locally for the "since your last check" diff (`snapshots/`, git-ignored).

## Credits

Started from the [Tavily hackathon starter](https://github.com/lakshyaag-tavily/tavily-hackathon-starter) (`quickstart/` and `langchain-deepagents/` are from that starter and are not used by Buffer Zone). Not affiliated with Sound Transit or King County Metro.
