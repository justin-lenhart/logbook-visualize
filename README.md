# logbook-visualize

Metabase dashboards over the self-hosted Grist pilot logbook on crushbox.
Grist stays the single source of truth (pure backend); Metabase is a
read-only, prettier frontend.

## Status — BETA (merged to `main` 2026-07-28)

Functional and fully verified, not yet aesthetically polished. Canonical
on **`main`** as of 2026-07-28 (the `metabase-build` branch was merged in +
pushed; kept for history). Still beta = aesthetic polish + schema gaps ahead,
not correctness — all 56 verified cards match live Grist.

This is the visualization half of the larger logbook system. The import
half is **live as of 2026-07-23**: SkedPlus files dropped on the Mac
auto-import into Grist via Syncthing + systemd watchers (see the `logbook`
repo — canonical on `main`, Grist-based since the 2026-07-26 merge; its
`logbook-grist`/`distribute`/`enhanced-map` branches are merged/deprecated).
Airtable is fully retired — frozen pre-cutover backup only.
This frontend is the remaining beta piece. System-level roadmap:
`~/Developer/homelab/TODO.md` ("🎯 End state" section).

Toward 1.0 from here:
- **Aesthetic pass** — theming/branding, tile sizing, number formatting,
  chart colors (Metabase appearance settings are admin-UI or
  enterprise-API territory; the free tier still allows layout + viz
  polish per card).
- **Close the schema gaps** (below) so the Application Reference
  dashboard can fully replace the gh-pages app sheets — each needs a
  USER-approved Grist schema addition; never invent the numbers.
- **Currency/recency extras** as flying picks up: rolling 30/60/90-day
  tiles, landings currency (61.57), IFR currency inputs if approaches/
  holds get logged consistently.

**URL: <http://100.78.232.7:3000>** (Tailscale-only bind, like Grist).
Login: `whoostie@gmail.com`; the admin password lives on crushbox in the
gitignored **`~/Developer/logbook-visualize/.env`** (`MB_ADMIN_PASSWORD`,
chmod 600 — never committed, never printed). The landing page is the
**Daily Ops** dashboard; **Application Reference**, **Trip Efficiency &
Duty Legality** and **Efficiency** are the other dashboards (all in
the *Logbook* collection).

## Architecture

```
Grist doc (live)                       Metabase container
/srv/appdata/grist/docs/<docId>.grist  metabase/metabase:latest
        │  read-only                   bound to 100.78.232.7:3000
        │  SQLite online backup        app data: /srv/appdata/metabase/data
        ▼  (cron, every min)           heap capped at 1 GB
/srv/appdata/metabase/db/logbook.db ──► mounted read-only at /logbook
(plain SQLite: Flights, Trips,         datasource "Logbook" (SQLite)
 Duty_Periods, Aircraft,
 RSR_Metrics only)
```

- **`sync-grist.sh`** (cron, every minute — a run takes about half a
  second; single crontab line commented `# logbook-visualize sync`) opens the live `.grist` file **read-only**
  (SQLite URI `mode=ro`) and copies it with the SQLite **Online Backup
  API** — the same mechanism as the `sqlite3` CLI's `.backup` command.
  (The `sqlite3` CLI is not installed on crushbox and installing needs
  sudo, so the script uses Python's stdlib `sqlite3.Connection.backup`.)
  The copy is pruned to the five scope tables (Airports and all
  `_grist_*`/summary tables are dropped **from the copy only**), then
  written into the destination with a second in-place backup so the
  file's inode never changes under the container's bind mount.
  Log: `/srv/appdata/metabase/sync.log` (self-truncating). A line is
  written only when the copy differs from the previous one, or on
  failure — the heartbeat is the dashboards' **Last Sync** tile, not the
  log. A lock keeps a manual run and the cron run apart.
- Grist is **never written to** — no API writes, no schema changes, no
  helper columns were added.
- Grist formula/rollup values (`Total_Landing`, `Actual_*`,
  `Flight_Month`, `Trip_Month`, `Category`, `Class`,
  `Engine_Category_from_Aircraft`, Aircraft hour rollups) are
  **materialized** in the SQLite file — all
  cards use them as-is and never recompute them.

## Data semantics

- `Legacy_Summary = true` flights are pre-airline **career aggregate
  rows**: included in career/application totals, **excluded** from
  monthly trends and current-month tiles.
- Monthly airline-ops trend filters `Operation = 'Part 121'`.
- `Dual_Given` = instructor time; `Dual_Received` = instruction received.
- Dates are epoch seconds (UTC); month bucketing uses the materialized
  `Flight_Month` / `Trip_Month` Grist helper columns where possible.

## Dashboards

All four dashboards end with two freshness tiles (UTC, "HHMMZ | DD MMM YYYY"),
both stamped into `logbook.db` by `sync-grist.sh` as the `sync_meta` table:
**Data Last Changed** — the newest Grist action that touched a user table,
read from the doc's action history (layout-only edits are ignored) — and
**Last Sync** — when the once-a-minute copy last ran. Neither is page-load time.

**Daily Ops** (homepage, 21 data cards + the Last Update tile): career tiles (total / PIC / SIC /
night / instrument / XC / credit / landings / flights — legacy included),
a "Passengers Adventured" total (operated flights only — deadheads excluded), current-calendar-month tiles (auto-rolling `date('now','start of month')`
SQL — equivalent to a relative-date filter, chosen so the cards stay
native-SQL and verifiable), monthly block+credit trend (Part 121, legacy
excluded), planned-vs-actual block and credit by month, avg TAFB by
month, and Category / Class / Engine × Position
block-hour pivots.

**Application Reference** (14 data cards + the Last Update tile): headline numbers (total, PIC,
airplane, rotorcraft, fixed-wing turbine, FW-turbine PIC, all-turbine),
totals per FAA type (e.g. CL65 = CR2/CR5/CR7/CR9, subtypes flown listed) with
instructor time and last-flown, FAA 8710
hours-by-category matrix (incl. night T/O landings split PIC/SIC), class
hours PIC / SIC / dual received / total (ASEL / AMEL / Helicopter / Powered Lift;
each row sums to its total, and the airplane classes sum to the 8710 Airplane total),
three integrity checks that must read 0 (grand total minus categories, grand total
minus FAA types, non-deadhead flights with no aircraft), and
currency-by-recency block-hour buckets per FAA type (0–3 / 0–6 / 0–12 / 13–24 /
25–36 / 37–48 / 49–60 / older; calendar months back from the current month, the
first three cumulative).

**Trip Efficiency & Duty Legality** (24 data cards + a disclaimer card;
`scripts/provision_duty_legality.py`): ⚠️ **personal analytics, NOT a
compliance system** — the dashboard carries a visible disclaimer; the
company's official system is the sole legality authority. Part 117
legality awareness (citations verified vs eCFR through 2026-07-23):
per-duty FDP + block utilization vs Table A (§117.11, 8/9 h) and Table B
(§117.13, 9/14 h) shown as **floor–ceiling ranges** because local
acclimated report time is underivable (`Airports.UTC_Offset` is all
zeros — see GAPS); within-trip rest vs the §117.25(e) 10-h minimum;
all four §117.23 cumulative windows as progress bars (100 h/672 h,
1,000 h/365 d, 60 h/168 h, 190 h/672 h) plus rolling-by-day trend lines
with cap goal-lines. FDP = report→release (conservative proxy;
report→last-block-in also shown per duty). Deadhead excluded from
flight-time sums. Efficiency: credit/block per TAFB-day,
days-between-trips, planned-vs-actual variance, monthly trend, per-duty
and per-trip detail tables. **Drill-down:** dashboard filter widgets
(start/end date, trip, aircraft — typed values, not dropdowns, since
they're template-tag variables) and click-through from every summary
scalar to its underlying detail table. Rolling-window "current" cards
are deliberately unfiltered (always as-of-now).

**Efficiency** (`scripts/provision_efficiency.py`): your flown trips vs
SkyWest RSR averages for credit and block per duty period and per day, and TAFB
and duty per block and per credit. For each month, SkyWest = the average of the
CRJ200, CRJ550 and CRJ7&9 values in Grist `RSR_Metrics` (loaded by the logbook
repo's `import-rsr`). Cards: an overall Personal vs SkyWest table with an
Index, four monthly charts, a monthly table, per-trip detail and the RSR values.

## Verification

Every card is recomputed **independently from the live Grist REST API**
(not the synced SQLite) with tolerance 0.1 — see
[`verification-report.md`](verification-report.md). Current status:
**56/56 cards match** (21 Daily Ops + 11 Application Reference + 24 Trip
Efficiency & Duty Legality). The Efficiency dashboard has no verify script. Stage-1 plumbing check: Metabase `Flights`
row count == live Grist row count.

Note: the static gh-pages app sheets were generated 2026-06-21; numbers
here are live and legitimately differ where flights were logged since
(e.g. career total). Verification is always against **live Grist**, not
the static pages.

## GAPS — cells on the app pages that are NOT derivable from Grist

These appear on the public app sheets but have no source column in the
Grist doc. They were **not built** (no numbers invented, no columns added
to Grist). Schema additions that would close each gap are listed.

| Page cell | Why underivable | Schema addition that would fix it |
|-----------|-----------------|-----------------------------------|
| Military sortie counts (swa) | No sortie-count column anywhere; legacy rows aggregate hours only | `Flights.Sorties` (int) on legacy/military rows |
| PIC/SIC/Instr ×0.3 sortie conversions (swa) | Derived from sortie counts (above) | same as above |
| "Type Rated" flags (ual) | Not a column on `Aircraft` | `Aircraft.Type_Rated` (bool) |
| Manufacturer / Model split (ual) | `Aircraft.Aircraft` is a single short code (e.g. `AH-1Z`); no manufacturer column | `Aircraft.Manufacturer`, `Aircraft.Model` (text) |
| Milestone table (summary: 1000 FW-turbine-PIC, 1500 turbine, 1000 FW-turbine) | Milestone *targets* are business constants, not data; only the "have" side is derivable (built as headline scalars) | a small `Milestones` table (name, metric, target) |
| SWA "Aircraft Category Totals" buckets (Jet/Turbine, Military Trainers, Turbo Prop ME, Light Piston, Heli/Power Lift) | Bucket membership is app-specific business logic (e.g. T-6B's *instruction received* counted as SIC) not encoded in any column | `Aircraft.SWA_Bucket` (choice) — plus a decision on the Instr-Recv-as-SIC rule |
| Per-airframe merged rows (TH-57B/C, CRJ-200/700/900 on the pages) | Grist tracks them as separate Aircraft rows; the merge is page cosmetics. Dashboard shows them unmerged (honest, still verifiable) | none needed (could group by `FAA_Type` if merging is wanted) |
| Exact Table A/B legality limits (duty legality dashboard) | §117.11/§117.13 limits key off LOCAL acclimated report time. All times are stored in **UTC** and `Airports.UTC_Offset` is 0.0 for all 20,576 rows (never populated at the Airtable source; nothing pulls it at import), so local time is underivable — dashboard shows floor–ceiling utilization ranges instead. Note `Duty_Periods.Report_Airport` is also empty at source, but is derivable from each duty period's first-flight departure (54/70 resolve). | USER DECISION (shelved): only ~23 airports ever serve as report/release stations, all US — derive each one's IANA zone from lat/lon and compute the **DST-correct** offset at each report instant (a static per-airport scalar is DST-lossy; KPHX/KNYL are Arizona/no-DST). No Grist writes needed; materialize local times into the synced copy. |

## How to rebuild from scratch

```bash
cd ~/Developer/logbook-visualize
cp .env.example .env        # set MB_ADMIN_PASSWORD (generate one), TS_IP
./sync-grist.sh             # first copy of logbook.db
docker compose up -d        # Metabase on http://100.78.232.7:3000
python3 scripts/metabase_setup.py           # first-run setup + datasource
python3 scripts/provision_daily_ops.py      # Daily Ops + homepage
python3 scripts/provision_application_ref.py
python3 scripts/provision_duty_legality.py  # Trip Efficiency & Duty Legality
python3 scripts/provision_efficiency.py
python3 scripts/verify_daily_ops.py         # all four write verification-report.md
python3 scripts/verify_application_ref.py
python3 scripts/verify_duty_legality.py
printf '%s\n' '* * * * * /home/crushbox/Developer/logbook-visualize/sync-grist.sh # logbook-visualize sync' | crontab -
ln -s ~/Developer/logbook-visualize/logbook-refresh ~/.local/bin/logbook-refresh
```

All provisioning is idempotent (cards are archived and recreated by name;
dashboards updated in place). Everything uses the Python stdlib — no pip
installs needed on crushbox.

> ⚠️ Re-running a provision script recreates its cards with new ids, which
> **breaks the per-card public links** in `embed-urls.md` (re-run
> `scripts/enable_embeds.py` after). The two full-dashboard public links
> survive (dashboards are updated in place) — the Grist embed pages keep
> working without changes.

## Grist embedding (live since 2026-07-23)

The dashboards are embedded into the Grist doc as pages, via Custom-URL
widgets pointing at the public links in [`embed-urls.md`](embed-urls.md)
(with `#bordered=false&titled=false&refresh=60` — clean iframes that
re-run their queries every 60 seconds, so an open page follows the sync
without a reload):

- Grist page **"Analytics (Metabase)"** → Daily Ops dashboard
- Grist page **"Application Reference"** → Application Reference dashboard
- Grist page **"Efficiency"** → Efficiency dashboard
- Grist page **"Trip Efficiency & Duty Legality"** → third dashboard
  (public link minted 2026-07-28; add the Grist Custom-URL page pointing
  at it — same pattern as the other two)

The embeds render the live dashboards — **any appearance/content edit made
in Metabase auto-reflects in the Grist pages** (same URL, no re-embed
needed). Per-card public links also exist in `embed-urls.md` if Grist
pages ever want to compose individual charts widget-by-widget.

## Operations

- Sync cadence: every minute (`crontab -l` → the `# logbook-visualize sync`
  line). A Grist edit reaches Metabase within a minute, and an embedded
  dashboard picks it up on its next 60-second refresh — so about two
  minutes at worst with the page left open, no clicks.
- **`logbook-refresh`** (on PATH via `~/.local/bin`) forces a sync now and
  prints the result: `✓ Metabase synced 20:45:10 EST — 821 flights · 45
  trips · 137 duty periods · Grist last changed 20:28 (17 min ago)`, or `✗`
  and the reason with a non-zero exit. From another machine on the tailnet:
  `ssh crushbox@crushbox /home/crushbox/.local/bin/logbook-refresh`. Use it
  rather than `./sync-grist.sh`, which reports failure only in the log.
  Metabase runs with query caching off, so there is nothing to refresh on
  its side once the file is written.
- Metabase app data lives in `/srv/appdata/metabase/data` (H2). The
  synced SQLite is `/srv/appdata/metabase/db/logbook.db` — disposable,
  rebuilt every sync.
- Container: `docker compose ps` in this repo; JVM heap capped at 1 GB
  (crushbox has 31 GB shared with the media stack — 1 GB is plenty for
  a single-user instance).
