"""Authoritative-API and Postgres-backed data retrieval for ClearVis Step 1.

The router decides *what* to retrieve. Current gauge status is attempted from
NOAA before any database connection; local FLAI tables provide historical and
other supporting data when available. This module does not generate chart data
or visual encodings.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from .authoritative_water import fetch_noaa_gauge_status
from .paths import PACKAGE_DIR

CONNECTION_INFO: dict[int, dict[str, str]] = {}


LANDCOVER_CODE_MAP = {
    "11": "Water",
    "12": "Ice/Snow",
    "21": "Developed",
    "22": "Developed",
    "23": "Developed",
    "24": "Developed",
    "31": "Barren",
    "41": "Forest",
    "42": "Forest",
    "43": "Forest",
    "51": "Shrub",
    "52": "Shrub",
    "71": "Grassland",
    "72": "Grassland",
    "73": "Grassland",
    "74": "Grassland",
    "81": "Agriculture",
    "82": "Agriculture",
    "90": "Wetland",
    "95": "Wetland",
}


def load_env_file(start_dir: Path = PACKAGE_DIR) -> Path | None:
    candidates = [start_dir / ".env"]
    candidates.extend(parent / ".env" for parent in [start_dir, *start_dir.parents])
    for env_path in candidates:
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        return env_path
    return None


def json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value


def connect_postgres():
    load_env_file()
    try:
        import psycopg2
    except ImportError as exc:
        raise RuntimeError("psycopg2 is not installed") from exc

    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "postgres")
    raw_database = os.getenv("POSTGRES_DB", "ciroh")
    raw_host = os.getenv("POSTGRES_HOST", "localhost")
    raw_port = os.getenv("POSTGRES_PORT", "5432")

    host_candidates: list[tuple[str, str]] = []
    if raw_host not in {"postgres", "db"}:
        host_candidates.append((raw_host, raw_port))
    host_candidates.extend(
        [
            ("localhost", raw_port),
            ("127.0.0.1", raw_port),
            ("localhost", "5432"),
            ("127.0.0.1", "5432"),
            ("localhost", "5433"),
            ("127.0.0.1", "5433"),
            (raw_host, raw_port),
        ]
    )
    seen_hosts: set[tuple[str, str]] = set()
    host_candidates = [
        item for item in host_candidates if not (item in seen_hosts or seen_hosts.add(item))
    ]

    database_candidates = list(dict.fromkeys([raw_database, "ciroh", "flood_data"]))
    last_error: Exception | None = None
    for database in database_candidates:
        for host, port in host_candidates:
            try:
                conn = psycopg2.connect(
                    host=host,
                    port=port,
                    database=database,
                    user=user,
                    password=password,
                    connect_timeout=5,
                )
                conn.autocommit = True
                CONNECTION_INFO[id(conn)] = {"host": host, "port": port, "database": database}
                return conn
            except Exception as exc:
                last_error = exc
    raise RuntimeError(f"Could not connect to Postgres. Last error: {last_error}")


def fetch_all(conn, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    import psycopg2.extras

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(query, params)
        return [json_safe(dict(row)) for row in cur.fetchall()]


def fetch_one(conn, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = fetch_all(conn, query, params)
    return rows[0] if rows else None


def table_exists(conn, table_name: str, schema: str = "flai") -> bool:
    row = fetch_one(
        conn,
        """
        SELECT EXISTS (
          SELECT 1
          FROM information_schema.tables
          WHERE table_schema = %s AND lower(table_name) = lower(%s)
        ) AS exists;
        """,
        (schema, table_name),
    )
    return bool(row and row.get("exists"))


def missing_table(target_id: str, table_name: str) -> dict[str, Any]:
    return {
        "status": "not_available",
        "target_id": target_id,
        "message": f"Required table flai.{table_name} was not found in Postgres.",
        "records": [],
        "source": {"type": "postgres", "table": f"flai.{table_name}"},
    }


def get_primary_location(entities: dict[str, Any]) -> dict[str, Any] | None:
    for location in entities.get("locations") or []:
        if isinstance(location, dict) and location.get("type") == "county":
            return location
    locations = entities.get("locations") or []
    return locations[0] if locations else None


def resolve_county(conn, entities: dict[str, Any]) -> dict[str, Any] | None:
    if not table_exists(conn, "tclcounties") or not table_exists(conn, "tclstates"):
        return None
    location = get_primary_location(entities)
    if not location:
        return None
    county_name = str(location.get("name") or location.get("raw") or "").replace(" County", "").strip()
    state = str(location.get("state") or location.get("state_abbr") or "AL").strip()
    state = "AL" if state.lower() in {"", "unspecified", "alabama"} else state
    return fetch_one(
        conn,
        """
        SELECT c.fips_county_code,
               c.county,
               c.idstate AS state_abbr,
               s.state,
               c.areasqmi::float AS area_sqmi,
               ST_Y(ST_Transform(ST_Centroid(c.geometry), 4326))::float AS centroid_latitude,
               ST_X(ST_Transform(ST_Centroid(c.geometry), 4326))::float AS centroid_longitude
        FROM flai.tclcounties c
        JOIN flai.tclstates s ON s.idstate = c.idstate
        WHERE lower(c.county) = lower(%s)
          AND (c.idstate = %s OR lower(s.state) = lower(%s))
        LIMIT 1;
        """,
        (county_name, state.upper(), state),
    )


def resolve_counties(conn, entities: dict[str, Any]) -> list[dict[str, Any]]:
    counties = []
    seen: set[str] = set()
    for location in entities.get("locations") or []:
        if not isinstance(location, dict) or location.get("type") != "county":
            continue
        county = resolve_county(conn, {"locations": [location]})
        if not county:
            continue
        fips = str(county.get("fips_county_code") or "")
        if fips and fips not in seen:
            counties.append(county)
            seen.add(fips)
    return counties


def no_location(target_id: str, entities: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "no_location",
        "target_id": target_id,
        "message": "No resolvable county location was available for this retrieval target.",
        "entities": entities,
        "records": [],
    }


def county_not_found(target_id: str, entities: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "county_not_found",
        "target_id": target_id,
        "message": "The requested county was not found in flai.tclcounties.",
        "entities": entities,
        "records": [],
    }


def ok_payload(
    target_id: str,
    records: list[dict[str, Any]],
    *,
    source_table: str,
    county: dict[str, Any] | None,
    query_role: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "status": "ok",
        "target_id": target_id,
        "records": records,
        "summary": {"record_count": len(records)},
        "source": {"type": "postgres", "table": source_table, "query_role": query_role},
        "resolved_county": county,
    }
    if extra:
        payload.update(extra)
    return payload


def retrieve_precipitation_history(conn, county: dict[str, Any] | None, limit: int) -> dict[str, Any]:
    target_id = "precipitation_history"
    if not table_exists(conn, "tblmonthlyprecipitation"):
        return missing_table(target_id, "tblmonthlyprecipitation")
    if not county:
        return no_location(target_id, {})
    rows = fetch_all(
        conn,
        """
        SELECT make_date(year::int, month::int, 1)::text AS date,
               year::int AS year,
               month::int AS month,
               totalprecipitation_in::float AS precipitation_in
        FROM flai.tblmonthlyprecipitation
        WHERE fips_county_code = %s
        ORDER BY year DESC, month DESC
        LIMIT %s;
        """,
        (county["fips_county_code"], limit),
    )
    rows.reverse()
    return ok_payload(target_id, rows, source_table="flai.tblmonthlyprecipitation", county=county, query_role="latest_monthly_precipitation")


def retrieve_precipitation_history_for_counties(
    conn,
    counties: list[dict[str, Any]],
    limit: int,
) -> dict[str, Any]:
    target_id = "precipitation_history"
    if not table_exists(conn, "tblmonthlyprecipitation"):
        return missing_table(target_id, "tblmonthlyprecipitation")
    if not counties:
        return no_location(target_id, {})
    fips_codes = [county["fips_county_code"] for county in counties]
    rows = fetch_all(
        conn,
        """
        WITH ranked AS (
            SELECT p.fips_county_code,
                   c.county,
                   make_date(p.year::int, p.month::int, 1)::text AS date,
                   p.year::int AS year,
                   p.month::int AS month,
                   p.totalprecipitation_in::float AS precipitation_in,
                   row_number() OVER (
                       PARTITION BY p.fips_county_code
                       ORDER BY p.year DESC, p.month DESC
                   ) AS rn
            FROM flai.tblmonthlyprecipitation p
            JOIN flai.tclcounties c ON c.fips_county_code = p.fips_county_code
            WHERE p.fips_county_code = ANY(%s)
        )
        SELECT county AS series,
               county,
               fips_county_code,
               date,
               year,
               month,
               precipitation_in
        FROM ranked
        WHERE rn <= %s
        ORDER BY county, year, month;
        """,
        (fips_codes, limit),
    )
    return ok_payload(
        target_id,
        rows,
        source_table="flai.tblmonthlyprecipitation",
        county=counties[0],
        query_role="latest_monthly_precipitation_multi_county",
        extra={"resolved_counties": counties},
    )


def retrieve_flood_history(conn, county: dict[str, Any] | None, limit: int) -> dict[str, Any]:
    target_id = "flood_history"
    if not table_exists(conn, "tblfloodevents"):
        return missing_table(target_id, "tblfloodevents")
    if not county:
        return no_location(target_id, {})
    records = fetch_all(
        conn,
        """
        SELECT et.eventtype AS event_type,
               e.begindate::text AS event_date,
               e.warning_zone,
               ST_Y(e.geometry)::float AS latitude,
               ST_X(e.geometry)::float AS longitude
        FROM flai.tblfloodevents e
        LEFT JOIN flai.tcleventtypes et ON et.ideventtype = e.ideventtype
        WHERE e.fips_county_code = %s
        ORDER BY e.begindate DESC
        LIMIT %s;
        """,
        (county["fips_county_code"], limit),
    )
    summary_records = fetch_all(
        conn,
        """
        SELECT et.eventtype AS event_type,
               count(*)::int AS event_count,
               max(e.begindate)::text AS latest_event_date
        FROM flai.tblfloodevents e
        LEFT JOIN flai.tcleventtypes et ON et.ideventtype = e.ideventtype
        WHERE e.fips_county_code = %s
        GROUP BY et.eventtype
        ORDER BY event_count DESC;
        """,
        (county["fips_county_code"],),
    )
    yearly_counts = fetch_all(
        conn,
        """
        SELECT EXTRACT(YEAR FROM e.begindate)::int AS year,
               count(*)::int AS event_count
        FROM flai.tblfloodevents e
        WHERE e.fips_county_code = %s
        GROUP BY year
        ORDER BY year;
        """,
        (county["fips_county_code"],),
    )
    return ok_payload(
        target_id,
        records,
        source_table="flai.tblfloodevents",
        county=county,
        query_role="recent_flood_events",
        extra={"views": {"event_type_summary": summary_records, "yearly_counts": yearly_counts}},
    )


def retrieve_svi(conn, county: dict[str, Any] | None, limit: int) -> dict[str, Any]:
    target_id = "social_vulnerability_historical"
    if not table_exists(conn, "tblsvi"):
        return missing_table(target_id, "tblsvi")
    if not county:
        return no_location(target_id, {})
    rows = fetch_all(
        conn,
        """
        WITH ranked_svi AS (
            SELECT s.release_year::int AS release_year,
                   s.idsvitheme,
                   s.idsvivariable,
                   t.theme,
                   v.svivariable AS indicator,
                   s.svivalue::float AS percentile,
                   s.overallnational::float AS overall_national,
                   s.overallstate::float AS overall_state,
                   row_number() OVER (
                       PARTITION BY s.fips_county_code,
                                    s.release_year,
                                    s.idsvitheme,
                                    s.idsvivariable
                       ORDER BY s.idsvirecord DESC
                   ) AS duplicate_rank
            FROM flai.tblsvi s
            JOIN flai.tclsvithemes t ON t.idsvitheme = s.idsvitheme
            LEFT JOIN flai.tclsvivariables v ON v.idsvivariable = s.idsvivariable
            WHERE s.fips_county_code = %s
        )
        SELECT release_year,
               theme,
               indicator,
               percentile,
               overall_national,
               overall_state
        FROM ranked_svi
        WHERE duplicate_rank = 1
        ORDER BY release_year DESC, theme, indicator NULLS FIRST
        LIMIT %s;
        """,
        (county["fips_county_code"], limit),
    )
    rows = deduplicate_svi_rows(rows)
    return ok_payload(target_id, rows, source_table="flai.tblsvi", county=county, query_role="svi_theme_and_variable_rows")


def deduplicate_svi_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one row for each logical SVI indicator, preserving query order.

    Postgres performs this deduplication before applying the row limit.  This
    second pass protects callers when legacy views or test doubles still return
    duplicate logical rows.  The SQL orders duplicates newest-first, so keeping
    the first row also keeps the latest loaded value.
    """

    deduplicated: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any, Any]] = set()
    for row in rows:
        identity = (row.get("release_year"), row.get("theme"), row.get("indicator"))
        if identity in seen:
            continue
        seen.add(identity)
        deduplicated.append(row)
    return deduplicated


def retrieve_land_cover(conn, county: dict[str, Any] | None, _limit: int) -> dict[str, Any]:
    target_id = "land_cover_distribution"
    if not table_exists(conn, "tbllandcover"):
        return missing_table(target_id, "tbllandcover")
    if not county:
        return no_location(target_id, {})
    row = fetch_one(
        conn,
        """
        SELECT name, classification
        FROM flai.tbllandcover
        WHERE name ILIKE %s
        LIMIT 1;
        """,
        (county["county"],),
    )
    if not row or not row.get("classification"):
        return ok_payload(
            target_id,
            [],
            source_table="flai.tbllandcover",
            county=county,
            query_role="county_land_cover_distribution",
            extra={"status": "no_records", "message": "No land-cover row matched the county name."},
        )
    grouped: dict[str, float] = {}
    for code, value in dict(row["classification"]).items():
        label = LANDCOVER_CODE_MAP.get(str(code).strip())
        if not label:
            continue
        try:
            amount = float(value)
        except (TypeError, ValueError):
            continue
        grouped[label] = grouped.get(label, 0.0) + amount
    total = sum(grouped.values()) or 1.0
    records = [
        {
            "category": label,
            "raw_amount": round(amount, 3),
            "percent_area": round((amount / total) * 100, 2),
        }
        for label, amount in sorted(grouped.items(), key=lambda item: item[1], reverse=True)
    ]
    return ok_payload(target_id, records, source_table="flai.tbllandcover", county=county, query_role="county_land_cover_distribution")


def retrieve_river_gauge_status(conn, county: dict[str, Any] | None, _limit: int) -> dict[str, Any]:
    target_id = "river_gauge_status"
    if not county:
        return no_location(target_id, {})

    authoritative_error: str | None = None
    try:
        return fetch_noaa_gauge_status(county)
    except Exception as exc:
        authoritative_error = f"{type(exc).__name__}: {exc}"

    if not table_exists(conn, "tblrivergauge"):
        payload = missing_table(target_id, "tblrivergauge")
        payload["authoritative_attempt"] = {
            "status": "unavailable",
            "provider": "NOAA/NWS National Water Prediction Service",
            "reason": authoritative_error,
        }
        return payload
    row = fetch_one(
        conn,
        """
        SELECT rg.sitename AS gauge_id,
               rg.year::int AS year,
               rg.gageheight::float AS stage_ft,
               rg.gageheightmax::float AS max_stage_ft,
               rg.discharge::float AS discharge_cfs,
               ST_Distance(rg.geometry, anchor.g) AS distance_degrees
        FROM flai.tblrivergauge rg,
             (SELECT ST_Transform(ST_Centroid(geometry), 4326) AS g
              FROM flai.tclcounties
              WHERE fips_county_code = %s) anchor
        WHERE rg.gageheight IS NOT NULL
        ORDER BY rg.year DESC, ST_Distance(rg.geometry, anchor.g) ASC
        LIMIT 1;
        """,
        (county["fips_county_code"],),
    )
    records = []
    if row:
        stage = float(row.get("stage_ft") or 0.0)
        max_stage = row.get("max_stage_ft")
        year = int(row["year"])
        records.append(
            {
                "observation_period": str(year),
                "observation_period_year": year,
                "timestamp_precision": "year",
                "gauge_id": row.get("gauge_id"),
                "stage_ft": round(stage, 2),
                "discharge_cfs": row.get("discharge_cfs"),
                "historical_max_stage_ft": (
                    round(float(max_stage), 2) if max_stage is not None else None
                ),
                "freshness_status": "historical",
                "current_claim_allowed": False,
                "official_thresholds_available": False,
                "official_thresholds": [],
                "threshold_provenance": None,
            }
        )
    payload = ok_payload(
        target_id,
        records,
        source_table="flai.tblrivergauge",
        county=county,
        query_role="nearest_latest_stored_gauge_record",
    )
    payload["source"].update(
        {
            "observation_class": "annual_historical_record",
            "timestamp_precision": "year",
        }
    )
    payload["authoritative_attempt"] = {
        "status": "unavailable",
        "provider": "NOAA/NWS National Water Prediction Service",
        "reason": authoritative_error,
    }
    payload["semantic_quality"] = {
        "observation_class": "historical_fallback",
        "timestamp_precision": "year",
        "current_claim_allowed": False,
        "thresholds_are_official": False,
        "estimated_thresholds_used": False,
        "warning": (
            "The local table supplies an annual historical record, not a current "
            "sensor observation. No flood threshold or status is inferred."
        ),
    }
    return payload


def retrieve_river_gauge_history(conn, county: dict[str, Any] | None, limit: int) -> dict[str, Any]:
    target_id = "river_gauge_history"
    if not table_exists(conn, "tblrivergauge"):
        return missing_table(target_id, "tblrivergauge")
    if not county:
        return no_location(target_id, {})
    raw = fetch_all(
        conn,
        """
        SELECT rg.sitename AS gauge_id,
               rg.year::int AS year,
               rg.gageheight::float AS stage_ft,
               rg.gageheightmax::float AS max_stage_ft,
               rg.discharge::float AS discharge_cfs,
               ST_Distance(rg.geometry, anchor.g) AS distance_degrees
        FROM flai.tblrivergauge rg,
             (SELECT ST_Transform(ST_Centroid(geometry), 4326) AS g
              FROM flai.tclcounties
              WHERE fips_county_code = %s) anchor
        WHERE rg.gageheight IS NOT NULL
        ORDER BY ST_Distance(rg.geometry, anchor.g) ASC, rg.sitename ASC, rg.year DESC
        LIMIT 120;
        """,
        (county["fips_county_code"],),
    )
    by_site: dict[str, list[dict[str, Any]]] = {}
    for row in raw:
        site = str(row.get("gauge_id") or "").strip()
        if site:
            by_site.setdefault(site, []).append(row)
    selected_site = None
    selected_rows: list[dict[str, Any]] = []
    for site, rows in by_site.items():
        if len(rows) > len(selected_rows):
            selected_site = site
            selected_rows = rows
    records = [
        {
            "observation_period": str(int(row["year"])),
            "timestamp_precision": "year",
            "year": row["year"],
            "gauge_id": row.get("gauge_id"),
            "stage_ft": row.get("stage_ft"),
            "historical_max_stage_ft": row.get("max_stage_ft"),
            "discharge_cfs": row.get("discharge_cfs"),
        }
        for row in sorted(selected_rows, key=lambda item: int(item["year"]))[-limit:]
    ]
    return ok_payload(
        target_id,
        records,
        source_table="flai.tblrivergauge",
        county=county,
        query_role="nearest_gauge_history",
        extra={"selected_gauge": selected_site},
    )


def retrieve_infrastructure(conn, county: dict[str, Any] | None, limit: int) -> dict[str, Any]:
    target_id = "critical_infrastructure"
    if not table_exists(conn, "tblinfrastructure"):
        return missing_table(target_id, "tblinfrastructure")
    if not county:
        return no_location(target_id, {})
    rows = fetch_all(
        conn,
        """
        SELECT i.category AS asset_type,
               i.name,
               i.address,
               i.city,
               i.county,
               ST_Y(i.geometry)::float AS latitude,
               ST_X(i.geometry)::float AS longitude
        FROM flai.tblinfrastructure i,
             (SELECT geometry, county
              FROM flai.tclcounties
              WHERE fips_county_code = %s) c
        WHERE i.geometry IS NOT NULL
          AND ST_Covers(
                c.geometry,
                ST_Transform(i.geometry, ST_SRID(c.geometry))
              )
        ORDER BY i.category, i.name
        LIMIT %s;
        """,
        (county["fips_county_code"], limit),
    )
    return ok_payload(target_id, rows, source_table="flai.tblinfrastructure", county=county, query_role="county_critical_infrastructure")


def not_supported(target_id: str, reason: str) -> dict[str, Any]:
    return {
        "status": "not_available",
        "target_id": target_id,
        "message": reason,
        "records": [],
        "source": {"type": "postgres", "table": None, "query_role": "not_supported"},
    }


RETRIEVERS = {
    "precipitation_history": retrieve_precipitation_history,
    "flood_history": retrieve_flood_history,
    "social_vulnerability_historical": retrieve_svi,
    "land_cover_distribution": retrieve_land_cover,
    "river_gauge_status": retrieve_river_gauge_status,
    "river_gauge_history": retrieve_river_gauge_history,
    "critical_infrastructure": retrieve_infrastructure,
}


def retrieve_target(conn, target_id: str, county: dict[str, Any] | None, entities: dict[str, Any], limit: int) -> dict[str, Any]:
    if county is None and get_primary_location(entities):
        return county_not_found(target_id, entities)
    if target_id == "county_elevation":
        return not_supported(target_id, "No county elevation or terrain table is currently present in the FLAI Postgres schema.")
    if target_id == "flood_inundation_noaa":
        return not_supported(target_id, "No NOAA inundation table is currently present in the FLAI Postgres schema.")
    if target_id == "precipitation_prediction":
        return not_supported(target_id, "No forecast precipitation table is currently present in the FLAI Postgres schema.")
    retriever = RETRIEVERS.get(target_id)
    if not retriever:
        return not_supported(target_id, "No retriever has been registered for this target.")
    return retriever(conn, county, limit)


def retrieve_data_for_plan(
    retrieval_plan: list[dict[str, Any]],
    entities: dict[str, Any],
    *,
    limit: int = 50,
) -> dict[str, Any]:
    targets: dict[str, dict[str, Any]] = {}
    authoritative_errors: dict[str, str] = {}
    primary_location = get_primary_location(entities)

    # Current gauge status is an authoritative API route and must not depend on
    # the local database being reachable merely to resolve a county centroid.
    for item in retrieval_plan:
        target_id = item["target_id"]
        if target_id != "river_gauge_status" or target_id in targets:
            continue
        if not primary_location:
            continue
        try:
            targets[target_id] = fetch_noaa_gauge_status(primary_location)
        except Exception as exc:
            authoritative_errors[target_id] = f"{type(exc).__name__}: {exc}"

    pending = [
        item for item in retrieval_plan if item["target_id"] not in targets
    ]
    if not pending:
        resolved_county = next(
            (
                payload.get("resolved_county")
                for payload in targets.values()
                if payload.get("resolved_county")
            ),
            None,
        )
        return {
            "status": "ok",
            "connection": {
                "status": "not_required",
                "reason": "All requested targets were retrieved from authoritative APIs.",
            },
            "resolved_county": resolved_county,
            "resolved_counties": [resolved_county] if resolved_county else [],
            "targets": targets,
            "summary": {
                "target_count": len(targets),
                "ok_target_count": len(targets),
                "record_count": sum(
                    len(payload.get("records") or []) for payload in targets.values()
                ),
            },
        }

    try:
        conn = connect_postgres()
    except Exception as exc:
        database_error = str(exc)
        for item in pending:
            target_id = item["target_id"]
            target_payload: dict[str, Any] = {
                "status": "connection_error",
                "target_id": target_id,
                "message": database_error,
                "records": [],
            }
            if target_id in authoritative_errors:
                target_payload["message"] = (
                    "Authoritative retrieval and the local historical fallback "
                    "were both unavailable."
                )
                target_payload["authoritative_attempt"] = {
                    "status": "unavailable",
                    "provider": "NOAA/NWS National Water Prediction Service",
                    "reason": authoritative_errors[target_id],
                }
                target_payload["database_fallback"] = {
                    "status": "connection_error",
                    "reason": database_error,
                }
            targets[target_id] = target_payload
        ok_count = sum(
            1 for payload in targets.values() if payload.get("status") == "ok"
        )
        return {
            "status": "partial" if ok_count else "connection_error",
            "message": database_error,
            "connection": {
                "status": "connection_error",
                "reason": database_error,
            },
            "targets": targets,
            "summary": {
                "target_count": len(targets),
                "ok_target_count": ok_count,
                "record_count": sum(
                    len(payload.get("records") or []) for payload in targets.values()
                ),
            },
        }

    connection_info = CONNECTION_INFO.get(id(conn), {})
    try:
        counties = resolve_counties(conn, entities)
        county = counties[0] if counties else resolve_county(conn, entities)
        for item in retrieval_plan:
            target_id = item["target_id"]
            if target_id in targets:
                continue
            try:
                if target_id == "precipitation_history" and len(counties) > 1:
                    targets[target_id] = retrieve_precipitation_history_for_counties(
                        conn,
                        counties,
                        limit,
                    )
                else:
                    targets[target_id] = retrieve_target(conn, target_id, county, entities, limit)
            except Exception as exc:
                targets[target_id] = {
                    "status": "error",
                    "target_id": target_id,
                    "message": str(exc),
                    "records": [],
                }
        ok_count = sum(1 for payload in targets.values() if payload.get("status") == "ok")
        return {
            "status": "ok" if ok_count else "no_target_data",
            "connection": connection_info,
            "resolved_county": county,
            "resolved_counties": counties,
            "targets": targets,
            "summary": {
                "target_count": len(targets),
                "ok_target_count": ok_count,
                "record_count": sum(len(payload.get("records") or []) for payload in targets.values()),
            },
        }
    finally:
        CONNECTION_INFO.pop(id(conn), None)
        conn.close()
