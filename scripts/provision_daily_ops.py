"""Stage-2 provisioning: the "Daily Ops" dashboard (cards + layout) via the
Metabase API. Idempotent: deletes + recreates the dashboard's cards on re-run
(cards are looked up by name inside the Logbook collection).

Data semantics (see README):
- Legacy_Summary=1 rows are pre-airline career aggregates: INCLUDED in career
  totals, EXCLUDED from monthly trends and current-month tiles.
- Monthly airline-ops trend filters Operation='Part 121'.
- Formula/rollup values (Total_Landing, Actual_Block, Actual_Legs,
  Flight_Month, Trip_Month, *_from_Aircraft) are materialized by Grist in the
  synced SQLite — used as-is, never recomputed.

Usage: python3 scripts/provision_daily_ops.py
"""
from mb import Metabase

DASHBOARD_NAME = "Daily Ops"

# Cards removed from the dashboard; archived so they do not linger in the
# collection. Trip Credit Index (credit / TAFB) is retired: it is just
# 1 / (TAFB/credit), which the Efficiency dashboard compares with
# the SkyWest RSR system averages.
RETIRED_CARDS = {"Avg Trip Credit Index by Month"}

CUR_MONTH = ("Flight_Date >= strftime('%s', date('now','start of month')) "
             "AND Flight_Date < strftime('%s', date('now','start of month','+1 month')) "
             "AND Legacy_Summary = 0")

# Freshness tiles, stamped into logbook.db by sync-grist.sh (sync_meta, epoch
# UTC) and rendered as 'HHMMZ | DD MMM YYYY':
#   TS_SQL   — data_changed_at: when the Grist DATA last changed (newest
#              action on a user table). This is the "is this current?" answer.
#   SYNC_SQL — synced_at: when the once-a-minute copy to Metabase last ran.
def _stamp_sql(col):
    return (
        f"SELECT COALESCE(strftime('%H%M', {col}, 'unixepoch') || 'Z | ' || "
        f"strftime('%d', {col}, 'unixepoch') || ' ' || "
        f"CASE strftime('%m', {col}, 'unixepoch') "
        "WHEN '01' THEN 'Jan' WHEN '02' THEN 'Feb' WHEN '03' THEN 'Mar' "
        "WHEN '04' THEN 'Apr' WHEN '05' THEN 'May' WHEN '06' THEN 'Jun' "
        "WHEN '07' THEN 'Jul' WHEN '08' THEN 'Aug' WHEN '09' THEN 'Sep' "
        "WHEN '10' THEN 'Oct' WHEN '11' THEN 'Nov' WHEN '12' THEN 'Dec' END "
        f"|| ' ' || strftime('%Y', {col}, 'unixepoch'), 'unknown') "
        "FROM sync_meta LIMIT 1")


TS_SQL = _stamp_sql("data_changed_at")
SYNC_SQL = _stamp_sql("synced_at")
FRESHNESS_TITLES = ("Data Last Changed", "Last Sync")

# (name, sql, display, viz)
CARDS = [
    ("Ops: Last Update", TS_SQL, "scalar", {}),
    ("Ops: Last Sync", SYNC_SQL, "scalar", {}),
    # -- career totals (all ops, legacy INCLUDED) --
    ("Career: Total Time", "SELECT ROUND(SUM(Block_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: PIC", "SELECT ROUND(SUM(PIC_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: SIC", "SELECT ROUND(SUM(SIC_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: Night", "SELECT ROUND(SUM(Night_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: Instrument", "SELECT ROUND(SUM(Instrument_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: Cross Country", "SELECT ROUND(SUM(Cross_Country_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: Credit", "SELECT ROUND(SUM(Credit_Time),1) FROM Flights", "scalar", {"scalar.suffix": " h"}),
    ("Career: Landings", "SELECT CAST(SUM(Total_Landing) AS INT) FROM Flights", "scalar", {}),
    ("Career: Flights", "SELECT COUNT(*) FROM Flights", "scalar", {}),
    # Only flights the user operated: deadhead passengers are not counted.
    ("Passengers Adventured",
     "SELECT CAST(COALESCE(SUM(Passengers),0) AS INT) FROM Flights WHERE COALESCE(Deadhead, 0) = 0",
     "scalar", {}),

    # -- current calendar month (rolls over automatically; legacy excluded) --
    ("This Month: Block", f"SELECT ROUND(COALESCE(SUM(Block_Time),0),1) FROM Flights WHERE {CUR_MONTH}", "scalar", {"scalar.suffix": " h"}),
    ("This Month: Credit", f"SELECT ROUND(COALESCE(SUM(Credit_Time),0),1) FROM Flights WHERE {CUR_MONTH}", "scalar", {"scalar.suffix": " h"}),
    ("This Month: Flights", f"SELECT COUNT(*) FROM Flights WHERE {CUR_MONTH}", "scalar", {}),
    ("This Month: Landings", f"SELECT CAST(COALESCE(SUM(Total_Landing),0) AS INT) FROM Flights WHERE {CUR_MONTH}", "scalar", {}),

    # -- trends --
    ("Monthly Block & Credit (Part 121)",
     "SELECT Flight_Month AS Month, ROUND(SUM(Block_Time),1) AS Block, "
     "ROUND(SUM(Credit_Time),1) AS Credit FROM Flights "
     "WHERE Operation = 'Part 121' AND Legacy_Summary = 0 "
     "GROUP BY Flight_Month ORDER BY Flight_Month",
     "bar", {"graph.dimensions": ["Month"], "graph.metrics": ["Block", "Credit"]}),

    ("Planned vs Actual Block by Month",
     "SELECT Trip_Month AS Month, ROUND(SUM(Planned_Block),1) AS Planned, "
     "ROUND(SUM(Actual_Block),1) AS Actual FROM Trips "
     "GROUP BY Trip_Month ORDER BY Trip_Month",
     "bar", {"graph.dimensions": ["Month"], "graph.metrics": ["Planned", "Actual"]}),

    ("Planned vs Actual Credit by Month",
     "SELECT Trip_Month AS Month, ROUND(SUM(Planned_Credit),1) AS Planned, "
     "ROUND(SUM(Actual_Credit),1) AS Actual FROM Trips "
     "GROUP BY Trip_Month ORDER BY Trip_Month",
     "bar", {"graph.dimensions": ["Month"], "graph.metrics": ["Planned", "Actual"]}),

    ("Avg TAFB by Month",
     "SELECT Trip_Month AS Month, ROUND(AVG(TAFB),1) AS [Avg TAFB (h)] "
     "FROM Trips WHERE TAFB IS NOT NULL "
     "GROUP BY Trip_Month ORDER BY Trip_Month",
     "line", {"graph.dimensions": ["Month"], "graph.metrics": ["Avg TAFB (h)"]}),

    # -- pivots (career scope: all ops, legacy included) --
    ("Block by Category x Position",
     "SELECT Category AS Category, "
     "ROUND(SUM(CASE WHEN Flight_Position='PIC' THEN Block_Time ELSE 0 END),1) AS PIC, "
     "ROUND(SUM(CASE WHEN Flight_Position='SIC' THEN Block_Time ELSE 0 END),1) AS SIC, "
     "ROUND(SUM(Block_Time),1) AS Total FROM Flights "
     "WHERE Category IS NOT NULL GROUP BY 1 ORDER BY Total DESC",
     "table", {}),

    ("Block by Class x Position",
     "SELECT Class AS Class, "
     "ROUND(SUM(CASE WHEN Flight_Position='PIC' THEN Block_Time ELSE 0 END),1) AS PIC, "
     "ROUND(SUM(CASE WHEN Flight_Position='SIC' THEN Block_Time ELSE 0 END),1) AS SIC, "
     "ROUND(SUM(Block_Time),1) AS Total FROM Flights "
     "WHERE Class IS NOT NULL GROUP BY 1 ORDER BY Total DESC",
     "table", {}),

    ("Block by Engine x Position",
     "SELECT Engine_Category_from_Aircraft AS Engine, "
     "ROUND(SUM(CASE WHEN Flight_Position='PIC' THEN Block_Time ELSE 0 END),1) AS PIC, "
     "ROUND(SUM(CASE WHEN Flight_Position='SIC' THEN Block_Time ELSE 0 END),1) AS SIC, "
     "ROUND(SUM(Block_Time),1) AS Total FROM Flights "
     "WHERE Engine_Category_from_Aircraft IS NOT NULL GROUP BY 1 ORDER BY Total DESC",
     "table", {}),
]

# Dashboard layout: 24-column grid. (card name -> row, col, size_x, size_y)
# Scalars are kept >= 5 cols wide (with compact formatting off) so 4-digit
# hour totals like 1699.9 render in full instead of "1.7k".
LAYOUT = {}
for i, n in enumerate(["Career: Total Time", "Career: PIC", "Career: SIC",
                       "Career: Night"]):
    LAYOUT[n] = (0, i * 6, 6, 3)
for i, n in enumerate(["Career: Instrument", "Career: Cross Country",
                       "Career: Credit", "Career: Landings"]):
    LAYOUT[n] = (3, i * 6, 6, 3)
LAYOUT["Career: Flights"] = (6, 0, 12, 3)
LAYOUT["Passengers Adventured"] = (6, 12, 12, 3)
for i, n in enumerate(["This Month: Block", "This Month: Credit",
                       "This Month: Flights", "This Month: Landings"]):
    LAYOUT[n] = (9, i * 6, 6, 3)
LAYOUT["Monthly Block & Credit (Part 121)"] = (12, 0, 24, 6)
LAYOUT["Planned vs Actual Block by Month"] = (18, 0, 12, 6)
LAYOUT["Planned vs Actual Credit by Month"] = (18, 12, 12, 6)
LAYOUT["Avg TAFB by Month"] = (24, 0, 24, 6)
LAYOUT["Block by Category x Position"] = (30, 0, 8, 6)
LAYOUT["Block by Class x Position"] = (30, 8, 8, 6)
LAYOUT["Block by Engine x Position"] = (30, 16, 8, 6)
# Freshness tiles: small strip at the very bottom (small tile = small text)
LAYOUT["Ops: Last Update"] = (36, 0, 6, 2)
LAYOUT["Ops: Last Sync"] = (36, 6, 6, 2)

# Per-card dashcard visualization overrides (e.g. displayed title)
DASHCARD_VIZ = {"Ops: Last Update": {"card.title": FRESHNESS_TITLES[0]},
                "Ops: Last Sync": {"card.title": FRESHNESS_TITLES[1]}}


def get_logbook_db_id(mb):
    dbs = mb.get("/api/database")["data"]
    return next(d["id"] for d in dbs if d["name"] == "Logbook")


def ensure_collection(mb, name="Logbook"):
    cols = mb.get("/api/collection")
    for c in cols:
        if c.get("name") == name and not c.get("archived"):
            return c["id"]
    return mb.post("/api/collection", {"name": name})["id"]


def ensure_dashboard(mb, name, collection_id):
    existing = mb.get("/api/dashboard")
    items = existing if isinstance(existing, list) else existing.get("data", [])
    for d in items:
        if d["name"] == name and not d.get("archived"):
            return d["id"]
    return mb.post("/api/dashboard",
                   {"name": name, "collection_id": collection_id})["id"]


def archive_cards_by_name(mb, collection_id, names):
    items = mb.get(f"/api/collection/{collection_id}/items?models=card")
    for it in items.get("data", []):
        if it["name"] in names:
            mb.put(f"/api/card/{it['id']}", {"archived": True})


def provision(mb, cards, layout, dash_name, db_id, coll_id, dashcard_viz=None):
    archive_cards_by_name(mb, coll_id, {c[0] for c in cards})
    dash_id = ensure_dashboard(mb, dash_name, coll_id)

    made = {}
    for name, sql, display, viz in cards:
        if display == "scalar":
            # never abbreviate scalars ("1.7k") — show the full number
            viz = {"scalar.compact_primary_number": False, **viz}
        card = mb.native_card(name, sql, display=display, viz=viz,
                              collection_id=coll_id, database_id=db_id)
        made[name] = card["id"]
        print(f"  card {card['id']:>3}  {name}")

    dashcards = []
    for i, (name, *_rest) in enumerate(cards):
        r, c, sx, sy = layout[name]
        dashcards.append({"id": -(i + 1), "card_id": made[name],
                          "row": r, "col": c, "size_x": sx, "size_y": sy,
                          "visualization_settings":
                              (dashcard_viz or {}).get(name, {})})
    mb.put(f"/api/dashboard/{dash_id}", {"dashcards": dashcards})
    print(f"dashboard '{dash_name}' (id {dash_id}) laid out "
          f"with {len(dashcards)} cards")
    return dash_id, made


def main():
    mb = Metabase()
    mb.login()
    db_id = get_logbook_db_id(mb)
    coll_id = ensure_collection(mb)
    archive_cards_by_name(mb, coll_id, RETIRED_CARDS)
    dash_id, _ = provision(mb, CARDS, LAYOUT, DASHBOARD_NAME, db_id, coll_id,
                           dashcard_viz=DASHCARD_VIZ)
    # make Daily Ops the landing page
    mb.put("/api/setting/custom-homepage", {"value": True})
    mb.put("/api/setting/custom-homepage-dashboard", {"value": dash_id})
    print(f"homepage set to dashboard {dash_id}")


if __name__ == "__main__":
    main()
