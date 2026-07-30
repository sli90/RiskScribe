"""Authoritative, timestamped river-gauge retrieval for ClearVis.

The local FLAI river-gauge table contains annual historical values. It is a
useful fallback, but it cannot support a claim about the current gauge status.
This module retrieves current observations and official flood categories from
NOAA's National Water Prediction Service (NWPS) API when they are available.
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen


NWPS_BASE_URL = "https://api.water.noaa.gov/nwps/v1"
NWPS_DOCUMENTATION_URL = "https://api.water.noaa.gov/nwps/v1/docs/"
TIGERWEB_COUNTY_BASE_URL = (
    "https://tigerweb.geo.census.gov/arcgis/rest/services/"
    "TIGERweb/State_County/MapServer"
)
TIGERWEB_DOCUMENTATION_URL = (
    "https://tigerweb.geo.census.gov/tigerwebmain/TIGERweb_apps.html"
)
DEFAULT_RADIUS_DEGREES = 0.35
DEFAULT_MAX_AGE_HOURS = 6.0
INVALID_SENTINEL = -900.0


JsonGetter = Callable[[str, float], dict[str, Any]]


def _number(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result) or result <= INVALID_SENTINEL:
        return None
    return result


def _parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text or text.startswith("0001-"):
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _get_json(url: str, timeout_seconds: float) -> dict[str, Any]:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "ClearVis/0.2 (public-risk infographic research)",
        },
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("NOAA NWPS returned a non-object JSON payload.")
    return payload


def _arcgis_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _first_feature_attributes(payload: dict[str, Any], label: str) -> dict[str, Any]:
    if payload.get("error"):
        raise LookupError(f"Census TIGERweb rejected the {label} query: {payload['error']}")
    for feature in payload.get("features") or []:
        attributes = feature.get("attributes") if isinstance(feature, dict) else None
        if isinstance(attributes, dict):
            return attributes
    raise LookupError(f"Census TIGERweb returned no matching {label}.")


def resolve_census_county(
    county: dict[str, Any],
    *,
    timeout_seconds: float = 12.0,
    get_json: JsonGetter | None = None,
) -> dict[str, Any]:
    """Resolve a named U.S. county to an official GEOID and centroid.

    Existing coordinates are retained. Otherwise, the U.S. Census TIGERweb
    State/County service supplies the county identifier and centroid required
    for the spatial NOAA gauge query.
    """

    resolved = dict(county)
    latitude = _number(resolved.get("centroid_latitude"))
    longitude = _number(resolved.get("centroid_longitude"))
    if latitude is not None and longitude is not None:
        return resolved

    raw_name = str(
        resolved.get("county") or resolved.get("name") or resolved.get("raw") or ""
    ).strip()
    county_name = raw_name.split(",", 1)[0].strip()
    county_name = re.sub(r"\s+County$", "", county_name, flags=re.IGNORECASE).strip()
    state_value = str(resolved.get("state_abbr") or resolved.get("state") or "").strip()
    if not county_name or not state_value:
        raise ValueError("A county name and state are required for Census resolution.")

    get_json = get_json or _get_json
    state_where = (
        f"STUSAB = {_arcgis_literal(state_value.upper())} OR "
        f"NAME = {_arcgis_literal(state_value)}"
    )
    state_params = {
        "where": state_where,
        "outFields": "STATE,STUSAB,NAME",
        "returnGeometry": "false",
        "f": "json",
    }
    state_url = f"{TIGERWEB_COUNTY_BASE_URL}/0/query?{urlencode(state_params)}"
    state = _first_feature_attributes(
        get_json(state_url, timeout_seconds),
        "state",
    )
    state_fips = str(state.get("STATE") or "").strip()
    state_abbr = str(state.get("STUSAB") or "").strip()
    if not state_fips:
        raise LookupError("Census TIGERweb returned a state without a FIPS code.")

    county_where = (
        f"STATE = {_arcgis_literal(state_fips)} AND "
        f"(BASENAME = {_arcgis_literal(county_name)} OR "
        f"NAME = {_arcgis_literal(county_name + ' County')})"
    )
    county_params = {
        "where": county_where,
        "outFields": "GEOID,STATE,COUNTY,BASENAME,NAME,CENTLAT,CENTLON",
        "returnGeometry": "false",
        "f": "json",
    }
    county_url = f"{TIGERWEB_COUNTY_BASE_URL}/1/query?{urlencode(county_params)}"
    attributes = _first_feature_attributes(
        get_json(county_url, timeout_seconds),
        "county",
    )
    latitude = _number(attributes.get("CENTLAT"))
    longitude = _number(attributes.get("CENTLON"))
    if latitude is None or longitude is None:
        raise LookupError("Census TIGERweb returned a county without a valid centroid.")

    resolved.update(
        {
            "fips_county_code": str(attributes.get("GEOID") or "").strip(),
            "county": str(attributes.get("BASENAME") or county_name).strip(),
            "name": str(attributes.get("BASENAME") or county_name).strip(),
            "state_abbr": state_abbr or state_value.upper(),
            "state": str(state.get("NAME") or state_value).strip(),
            "centroid_latitude": latitude,
            "centroid_longitude": longitude,
            "geography_resolution": {
                "provider": "U.S. Census Bureau",
                "system": "TIGERweb State/County",
                "state_query_url": state_url,
                "county_query_url": county_url,
                "documentation_url": TIGERWEB_DOCUMENTATION_URL,
            },
        }
    )
    return resolved


def _haversine_km(
    first_latitude: float,
    first_longitude: float,
    second_latitude: float,
    second_longitude: float,
) -> float:
    radius_km = 6371.0088
    lat1 = math.radians(first_latitude)
    lat2 = math.radians(second_latitude)
    delta_lat = lat2 - lat1
    delta_lon = math.radians(second_longitude - first_longitude)
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(value)))


def _freshness(
    observed_at: datetime,
    *,
    now: datetime,
    max_age_hours: float,
) -> dict[str, Any]:
    age_hours = (now - observed_at).total_seconds() / 3600
    if age_hours < -0.25:
        status = "future_dated"
        current_claim_allowed = False
        reason = "The observation timestamp is materially later than the retrieval clock."
    elif age_hours <= max_age_hours:
        status = "fresh"
        current_claim_allowed = True
        reason = f"Observation age is within the {max_age_hours:g}-hour freshness limit."
    else:
        status = "stale"
        current_claim_allowed = False
        reason = f"Observation age exceeds the {max_age_hours:g}-hour freshness limit."
    return {
        "status": status,
        "observed_at": observed_at.isoformat().replace("+00:00", "Z"),
        "age_hours": round(max(0.0, age_hours), 3),
        "maximum_age_hours": max_age_hours,
        "current_claim_allowed": current_claim_allowed,
        "reason": reason,
    }


def _threshold_value(categories: dict[str, Any], category: str) -> float | None:
    value = categories.get(category) or {}
    if not isinstance(value, dict):
        return None
    return _number(value.get("stage"))


def _discharge_cfs(observation: dict[str, Any]) -> float | None:
    value = _number(observation.get("secondary"))
    unit = str(observation.get("secondaryUnit") or "").strip().lower()
    if value is None:
        return None
    if unit == "kcfs":
        return round(value * 1000, 3)
    if unit == "cfs":
        return round(value, 3)
    return None


def fetch_noaa_gauge_status(
    county: dict[str, Any],
    *,
    now: datetime | None = None,
    radius_degrees: float = DEFAULT_RADIUS_DEGREES,
    max_age_hours: float = DEFAULT_MAX_AGE_HOURS,
    timeout_seconds: float = 12.0,
    get_json: JsonGetter | None = None,
) -> dict[str, Any]:
    """Return the nearest timestamped NWPS stage observation to a county centroid.

    The result retains exact NWPS provenance. Official threshold fields are only
    emitted when NWPS supplies a non-sentinel value; nothing is estimated from a
    historical maximum.
    """

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    get_json = get_json or _get_json
    resolved_county = resolve_census_county(
        county,
        timeout_seconds=timeout_seconds,
        get_json=get_json,
    )
    latitude = _number(resolved_county.get("centroid_latitude"))
    longitude = _number(resolved_county.get("centroid_longitude"))
    if latitude is None or longitude is None:
        raise ValueError("A county centroid is required for NOAA gauge lookup.")

    radius = max(0.05, min(float(radius_degrees), 2.0))
    params = {
        "bbox.xmin": round(longitude - radius, 6),
        "bbox.ymin": round(latitude - radius, 6),
        "bbox.xmax": round(longitude + radius, 6),
        "bbox.ymax": round(latitude + radius, 6),
        "srid": "EPSG_4326",
    }
    list_url = f"{NWPS_BASE_URL}/gauges?{urlencode(params)}"
    listed = get_json(list_url, timeout_seconds)

    candidates: list[dict[str, Any]] = []
    for gauge in listed.get("gauges") or []:
        if not isinstance(gauge, dict):
            continue
        gauge_latitude = _number(gauge.get("latitude"))
        gauge_longitude = _number(gauge.get("longitude"))
        observation = (gauge.get("status") or {}).get("observed") or {}
        observed_at = _parse_timestamp(observation.get("validTime"))
        stage = _number(observation.get("primary"))
        unit = str(observation.get("primaryUnit") or "").strip().lower()
        if (
            gauge_latitude is None
            or gauge_longitude is None
            or observed_at is None
            or stage is None
            or unit not in {"ft", "foot", "feet"}
        ):
            continue
        gauge_state = str((gauge.get("state") or {}).get("abbreviation") or "")
        county_state = str(resolved_county.get("state_abbr") or "")
        if county_state and gauge_state and gauge_state.upper() != county_state.upper():
            continue
        freshness = _freshness(
            observed_at,
            now=now,
            max_age_hours=max_age_hours,
        )
        candidates.append(
            {
                "gauge": gauge,
                "observation": observation,
                "observed_at": observed_at,
                "stage": stage,
                "freshness": freshness,
                "distance_km": _haversine_km(
                    latitude,
                    longitude,
                    gauge_latitude,
                    gauge_longitude,
                ),
            }
        )
    if not candidates:
        raise LookupError("NOAA NWPS returned no timestamped stage gauge near the county centroid.")

    freshness_rank = {"fresh": 0, "stale": 1, "future_dated": 2}
    candidates.sort(
        key=lambda item: (
            freshness_rank.get(item["freshness"]["status"], 3),
            item["distance_km"],
            -item["observed_at"].timestamp(),
        )
    )
    selected = candidates[0]
    gauge = selected["gauge"]
    observation = selected["observation"]
    gauge_id = str(gauge.get("lid") or "").strip()
    if not gauge_id:
        raise LookupError("The selected NOAA gauge has no NWPS identifier.")

    metadata_url = f"{NWPS_BASE_URL}/gauges/{gauge_id}"
    metadata = get_json(metadata_url, timeout_seconds)
    flood = metadata.get("flood") or {}
    categories = flood.get("categories") or {}
    threshold_unit = str(flood.get("stageUnits") or "ft")
    thresholds = {
        category: value
        for category in ("action", "minor", "moderate", "major")
        if (value := _threshold_value(categories, category)) is not None
    }
    threshold_details = [
        {
            "category": category,
            "value": round(value, 3),
            "unit": threshold_unit,
            "provenance": "noaa_nwps_official",
            "source_url": metadata_url,
        }
        for category, value in thresholds.items()
    ]

    raw_category = str(observation.get("floodCategory") or "").strip().lower()
    invalid_categories = {
        "",
        "not_defined",
        "out_of_service",
        "obs_not_current",
        "fcst_not_current",
    }
    official_category = None if raw_category in invalid_categories else raw_category
    freshness = selected["freshness"]
    record: dict[str, Any] = {
        "observed_at": freshness["observed_at"],
        "timestamp_precision": "instant",
        "gauge_id": gauge_id,
        "gauge_name": metadata.get("name") or gauge.get("name"),
        "latitude": gauge.get("latitude"),
        "longitude": gauge.get("longitude"),
        "distance_from_county_centroid_km": round(selected["distance_km"], 3),
        "stage_ft": round(selected["stage"], 3),
        "discharge_cfs": _discharge_cfs(observation),
        "flood_category": official_category,
        "official_thresholds_available": bool(threshold_details),
        "official_thresholds": threshold_details,
        "threshold_provenance": "noaa_nwps_official" if threshold_details else None,
        "freshness_status": freshness["status"],
        "observation_age_hours": freshness["age_hours"],
        "current_claim_allowed": freshness["current_claim_allowed"],
    }
    threshold_field_names = {
        "action": "action_stage_ft",
        "minor": "minor_flood_stage_ft",
        "moderate": "moderate_flood_stage_ft",
        "major": "major_flood_stage_ft",
    }
    for category, value in thresholds.items():
        record[threshold_field_names[category]] = round(value, 3)
    if "minor" in thresholds:
        record["flood_stage_ft"] = round(thresholds["minor"], 3)
    if official_category:
        record["status"] = official_category

    attribution = metadata.get("dataAttribution") or []
    return {
        "status": "ok",
        "target_id": "river_gauge_status",
        "records": [record],
        "summary": {
            "record_count": 1,
            "candidate_gauge_count": len(candidates),
            "freshness": freshness,
            "official_thresholds_available": bool(threshold_details),
        },
        "source": {
            "type": "authoritative_api",
            "agency": "NOAA/NWS",
            "system": "National Water Prediction Service",
            "query_role": "nearest_timestamped_stage_observation",
            "observation_url": list_url,
            "metadata_url": metadata_url,
            "documentation_url": NWPS_DOCUMENTATION_URL,
            "retrieved_at": now.isoformat().replace("+00:00", "Z"),
            "data_attribution": attribution,
            "geography_resolution": resolved_county.get("geography_resolution"),
        },
        "resolved_county": resolved_county,
        "semantic_quality": {
            "observation_class": "current_sensor_observation",
            "timestamp_precision": "instant",
            "current_claim_allowed": freshness["current_claim_allowed"],
            "thresholds_are_official": bool(threshold_details),
            "estimated_thresholds_used": False,
        },
    }
