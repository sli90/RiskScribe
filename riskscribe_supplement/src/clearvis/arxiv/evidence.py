"""Resolve chart evidence from explicit tables or verified public snapshots.

This module never calls an LLM, reads credentials, or performs network requests.
The eight bundled source files are the exact, dated downloads used by the twenty
research cases. Topic aliases select sources; geography and period checks decide
whether those sources actually answer the request. No interpolation, imputation,
automatic country substitution, or synthetic example values are permitted.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable


RESOURCE_DIR = Path(__file__).parent / "resources" / "evidence"
YEAR_PATTERN = r"(?:18|19|20)\d{2}"
COUNTRIES = {
    "Brazil": ("brazil", "bra"),
    "China": ("china", "chn"),
    "India": ("india", "ind"),
    "Japan": ("japan", "jpn"),
    "Nigeria": ("nigeria", "nga"),
    "United States": ("united states", "usa", "u.s.", "us"),
}
ALIASES = {
    "noaa_co2": ("co2", "carbon dioxide"),
    "noaa_ch4": ("ch4", "methane"),
    "noaa_n2o": ("n2o", "nitrous oxide"),
    "nasa_global": ("temperature", "warming", "gistemp"),
    "nasa_zonal": ("hemisphere", "hemispheres", "latitude", "zonal"),
    "wb_population": ("population", "populations"),
    "wb_forest": ("forest", "forests", "forested", "deforestation"),
    "noaa_precip": ("precipitation", "rainfall"),
}
UNITS = {
    "noaa_co2": "ppm", "noaa_ch4": "ppb", "noaa_n2o": "ppb",
    "nasa_global": "degrees C", "nasa_zonal": "degrees C",
    "wb_population": "persons", "wb_forest": "percent of land area",
    "noaa_precip": "inches",
}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
REGIONS = {
    "Glob": "Global", "NHem": "Northern Hemisphere", "SHem": "Southern Hemisphere",
    "24N-90N": "24N-90N", "24S-24N": "24S-24N", "90S-24S": "90S-24S",
    "64N-90N": "64N-90N", "44N-64N": "44N-64N", "24N-44N": "24N-44N",
    "EQU-24N": "EQU-24N", "24S-EQU": "24S-EQU", "44S-24S": "44S-24S",
    "64S-44S": "64S-44S", "90S-64S": "90S-64S",
}
# Recognizing these names prevents a global/CONUS series being passed off as
# local evidence. Unknown explicit scope is also rejected by _scope_check.
OTHER_PLACES = (
    "canada", "mexico", "france", "germany", "united kingdom", "uk", "england",
    "australia", "italy", "spain", "russia", "indonesia", "south africa", "kenya",
    "pakistan", "bangladesh", "egypt", "argentina", "chile", "peru", "colombia",
    "africa", "asia", "europe", "antarctica", "alabama", "alaska", "arizona",
    "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
    "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas",
    "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan",
    "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada",
    "new hampshire", "new jersey", "new mexico", "new york", "north carolina",
    "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
    "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont",
    "virginia", "washington", "west virginia", "wisconsin", "wyoming", "london",
    "paris", "tokyo", "beijing", "delhi", "chicago", "houston", "mobile county",
)


def _normalized(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower().replace("₂", "2").replace("₄", "4")).strip()


def _contains(text: str, phrase: str) -> bool:
    return f" {_normalized(phrase)} " in f" {_normalized(text)} "


def _catalog() -> dict[str, dict[str, Any]]:
    return json.loads((RESOURCE_DIR / "source_catalog.json").read_text(encoding="utf-8"))


def available_sources() -> list[dict[str, Any]]:
    """Small source descriptions suitable for an intake model's routing prompt."""
    result = []
    for source_id, entry in _catalog().items():
        fields = ["year", "value"]
        if source_id.startswith("wb_"):
            fields.insert(1, "country")
        elif source_id == "nasa_zonal":
            fields.insert(1, "region")
        elif source_id in {"noaa_co2", "noaa_ch4", "noaa_n2o"}:
            fields.append("uncertainty")
        result.append({
            "id": source_id, "title": entry["title"], "url": entry["url"],
            "scope": entry["coverage"], "fields": fields, "unit": UNITS[source_id],
            "aliases": list(ALIASES[source_id]), "retrieved_at": entry["retrieved_date"],
            "notes": entry["notes"],
            **({"monthly_fields": ["year", "month", "month_name", "value"]}
               if source_id == "nasa_global" else {}),
        })
    return result


def _requested_years(request: str, explicit: list[int] | None) -> set[int]:
    if explicit is not None:
        if any(isinstance(y, bool) or not isinstance(y, int) or not 1800 <= y <= 2099 for y in explicit):
            raise ValueError("years must contain calendar-year integers between 1800 and 2099")
        return set(explicit)
    # Baseline years describe the measurement, not an additional requested time
    # window. Canvas dimensions are likewise not observation years.
    cleaned = re.sub(r"\b\d{3,5}\s*[x×]\s*\d{3,5}\b", "", request, flags=re.I)
    cleaned = re.sub(
        rf"\b{YEAR_PATTERN}\s*[-–—]\s*{YEAR_PATTERN}\s+(?:reference|baseline|mean)",
        "", cleaned, flags=re.I,
    )
    cleaned = re.sub(
        rf"(?:baseline|reference)(?:\s+period)?\s+(?:of\s+)?{YEAR_PATTERN}\s*[-–—]\s*{YEAR_PATTERN}",
        "", cleaned, flags=re.I,
    )
    result: set[int] = set()
    cleaned = re.sub(rf"\bbetween\s+({YEAR_PATTERN})\s+and\s+({YEAR_PATTERN})\b", lambda m: f"{m[1]}-{m[2]}", cleaned, flags=re.I)
    for match in re.finditer(rf"\b({YEAR_PATTERN})\s*(?:[-–—]|to|through|until)\s*({YEAR_PATTERN})\b", cleaned, re.I):
        first, last = map(int, match.groups())
        if last < first:
            raise ValueError("The requested year range ends before it starts")
        result.update(range(first, last + 1))
    result.update(int(year) for year in re.findall(rf"\b{YEAR_PATTERN}\b", cleaned))
    return result


def _geographies(request: str, explicit: list[str] | None) -> list[str]:
    if explicit is not None:
        if not all(isinstance(place, str) and place.strip() for place in explicit):
            raise ValueError("geography must contain nonempty place names")
        return list(explicit)
    result = [name for name, aliases in COUNTRIES.items() if any(_contains(request, a) for a in aliases)]
    result.extend(place for place in OTHER_PLACES if _contains(request, place))
    global_scope = re.sub(r"(?:rather than|not|instead of)\s+(?:the\s+)?(?:world|global)", "", request, flags=re.I)
    if re.search(r"\b(?:global|world|worldwide)\b", global_scope, re.I):
        result.append("Global")
    if re.search(r"\b(?:contiguous|conterminous|continental)\s+(?:united states|u s|us|usa)\b|\bconus\b", _normalized(request)):
        result = [p for p in result if p != "United States"]
        result.append("Contiguous United States")
    for name in ("Northern Hemisphere", "Southern Hemisphere"):
        if _contains(request, name):
            result.append(name)
    if _contains(request, "hemispheres") or _contains(request, "latitude"):
        result.append("Latitude bands")
    # Treat unrecognized explicit locations conservatively, including lowercase
    # names. A small list of clearly non-geographic complements avoids confusing
    # "in ppm" or "in a portrait infographic" with places.
    nonplaces = {"a", "an", "each", "one", "two", "three", "four", "five", "six", "ppm", "ppb", "inches", "degrees", "percent", "percentage", "percentages", "portrait", "landscape", "calendar", "annual", "monthly", "concentration", "concentrations", "population", "temperature", "regional", "absolute", "relative", "selected", "common", "atmospheric", "atmosphere", "order", "time", "detail", "comparison", "total", "the", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"}
    for match in re.finditer(r"\b(?:in|within|across)\s+(?:the\s+)?([A-Za-z][A-Za-z]+(?:[ -][A-Za-z][A-Za-z]+){0,2})", request, re.I):
        name = match.group(1)
        if _normalized(name).split()[0] in nonplaces:
            continue
        if any(_contains(name, known) for known in result):
            continue
        if not any(_contains(name, a) for aliases in COUNTRIES.values() for a in aliases):
            result.append(name)
    return list(dict.fromkeys(result))


def _select_sources(request: str, explicit: list[str] | None) -> list[str]:
    if explicit is not None:
        return list(dict.fromkeys(explicit))
    selected = [key for key, aliases in ALIASES.items() if any(_contains(request, a) for a in aliases)]
    if "nasa_global" in selected and re.search(r"warming contributions?", request, re.I) and not re.search(r"temperature|gistemp", request, re.I):
        selected.remove("nasa_global")
    if "nasa_zonal" in selected and "nasa_global" in selected:
        selected.remove("nasa_global")  # Zonal file already includes global annual means.
    return selected



def _measurement_error(source_id: str, request: str) -> str | None:
    """Reject requested measures absent from a source, retaining caveat prose."""
    if source_id in {"noaa_co2", "noaa_ch4", "noaa_n2o"}:
        unsupported = r"\bemissions?\b"
        message = "NOAA gas snapshots measure atmospheric concentration, not emissions. Supply an emissions dataset."
        measured = bool(re.search(r"concentration|accumulat|atmospher|\bppm\b|\bppb\b", request, re.I))
        if re.search(r"\bgrowth rates?\b", request, re.I) and not re.search(r"annual means?|consecutive|differences?|concentration", request, re.I):
            return "These NOAA snapshots contain annual mean concentrations, not NOAA's separately defined growth-rate series. Supply growth-rate observations or explicitly request differences between annual means."
    elif source_id in {"nasa_global", "nasa_zonal"}:
        unsupported = r"\babsolute temperatures?\b"
        message = "NASA snapshots contain temperature anomalies relative to 1951-1980, not absolute temperatures. Supply an absolute-temperature dataset."
        measured = bool(re.search(r"anomal", request, re.I))
    else:
        return None
    for match in re.finditer(unsupported, request, re.I):
        prefix = request[max(0, match.start() - 180):match.start()].lower()
        # "not emissions", "different from annual emissions", and similar
        # caveats describe the source's limitation, not an additional series.
        caveat = bool(re.search(
            r"\b(?:not|rather than|instead of|different from|differs from|distinct from|as opposed to)\s+(?:(?:annual|total|global|carbon|differences?|in|the)\s+){0,5}$",
            prefix,
        ))
        caveat = caveat or bool(re.search(
            r"\bwithout treating\b[^.!?;]{0,100}\bas\s+$", prefix,
        ))
        caveat = caveat or bool(re.search(
            r"\b(?:cannot|can not|can't|do not|does not)\s+(?:[a-z]+\s+){0,5}(?:identify|attribute|infer|measure|estimate|convert)\s+(?:[a-z]+\s+){0,5}$",
            prefix,
        ))
        explanatory = re.search(r"\bdistinguish\b([^.!?;]{0,160})$", prefix)
        if explanatory and measured and not re.search(r"\b(?:plot|chart|show|compare|quantify)\b", explanatory[1]):
            caveat = True
        if not caveat:
            return message
    return None

def _scope_check(source_id: str, request: str, places: list[str]) -> tuple[list[str], str | None]:
    measurement_error = _measurement_error(source_id, request)
    if measurement_error:
        return [], measurement_error
    canonical = []
    for place in places:
        canonical.append(next((name for name, aliases in COUNTRIES.items()
                               if any(_normalized(place) == _normalized(a) for a in aliases)), place))
    normalized = {_normalized(p) for p in canonical}
    global_names = {"global", "world", "worldwide"}
    regional_names = {"northern hemisphere", "southern hemisphere", "latitude bands", "hemispheres"}
    conus_names = {"contiguous united states", "conterminous united states", "continental united states", "conus"}
    if source_id.startswith("wb_"):
        if not canonical or not normalized <= {_normalized(c) for c in COUNTRIES}:
            return [], "Name one or more supported countries: Brazil, China, India, Japan, Nigeria, United States. These snapshots do not represent the world or other places."
        return canonical, None
    if source_id == "noaa_precip":
        # A mixed-source request can also mention global CO2/temperature.
        if not normalized.intersection(conus_names) or normalized - conus_names - global_names:
            return [], "The precipitation snapshot covers only the contiguous United States; supply a table for the requested geography."
        return ["Contiguous United States"], None
    allowed = global_names | (regional_names if source_id == "nasa_zonal" else set())
    if "noaa_precip" in _select_sources(request, None):
        allowed |= conus_names  # Shared request; never relabel a global measurement.
    if normalized - allowed:
        return [], f"{source_id} is a global or zonal measurement, not evidence for {', '.join(canonical)}. Supply data for that geography."
    return (["Global latitude bands"] if source_id == "nasa_zonal" else ["Global"]), None


def _number(value: Any) -> int | float | None:
    if value is None or value == "***" or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Boolean values are not measurements")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite measurements are not supported")
    return int(number) if number.is_integer() else number


def _source(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": entry["source_id"], "title": entry["title"], "url": entry["url"],
        "publisher": entry["publisher"], "retrieved_at": entry["retrieved_date"],
        "snapshot_sha256": entry["sha256"], "provenance": "public_source_snapshot",
        "documentation_url": entry["documentation_url"], "notes": entry["notes"],
    }


def _table(source: dict[str, Any], suffix: str, rows: list[dict[str, Any]], fields: list[str], unit: str, places: list[str]) -> dict[str, Any]:
    columns = []
    for name in fields:
        column: dict[str, Any] = {"name": name, "type": "string" if name in {"country", "region", "month_name"} else "number", "unit": ""}
        if name in {"value", "uncertainty"}:
            column["unit"] = unit
        elif name == "year":
            column["unit"] = "year"
        columns.append(column)
    return {
        "id": f"{source['id']}_{suffix}", "title": f"{source['title']} ({suffix})",
        "columns": columns, "rows": rows, "source": copy.deepcopy(source),
        "source_ids": [source["id"]],
        "scope": {"geography": places, "years": sorted({row["year"] for row in rows})},
        "transformations": "Selected source observations only; no interpolation or imputation.",
    }


def _load_snapshot(source_id: str, request: str, years: set[int], places: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    entry = _catalog()[source_id]
    raw = (RESOURCE_DIR / entry["raw_file"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError(f"Integrity check failed for {source_id}; restore the verified public snapshot")
    source = _source(entry)
    unit = UNITS[source_id]
    notes = [f"{source_id}: frozen public-source snapshot retrieved {source['retrieved_at']}. {entry['notes']}"]
    data = raw.decode("utf-8-sig")
    rows: list[dict[str, Any]] = []
    fields = ["year", "value"]
    extra_tables: list[dict[str, Any]] = []
    if source_id.startswith("wb_"):
        fields = ["year", "country", "value"]
        for item in json.loads(data)[1]:
            country = item["country"]["value"]
            value = _number(item["value"])
            if country in places and value is not None:
                rows.append({"year": int(item["date"]), "country": country, "value": value})
    else:
        lines = [line for line in data.splitlines() if line.strip() and not line.startswith("#")]
        if source_id == "nasa_global":
            lines = lines[1:]
        records = list(csv.DictReader(io.StringIO("\n".join(lines))))
        if source_id == "nasa_zonal":
            fields = ["year", "region", "value"]
            region_keys = ["NHem", "SHem"] if "hemisphere" in request.lower() else list(REGIONS)
            for item in records:
                for key in region_keys:
                    value = _number(item[key])
                    if value is not None:
                        rows.append({"year": int(item["Year"]), "region": REGIONS[key], "value": value})
        elif source_id == "nasa_global":
            for item in records:
                value = _number(item["J-D"])
                if value is not None:
                    rows.append({"year": int(item["Year"]), "value": value})
            if re.search(r"\bmonthly\b|\bmonths\b", request, re.I):
                monthly = []
                for item in records:
                    year = int(item["Year"])
                    if years and year not in years:
                        continue
                    for month, name in enumerate(MONTHS, 1):
                        value = _number(item[name])
                        if value is not None:
                            monthly.append({"year": year, "month": month, "month_name": name, "value": value})
                extra_tables.append(_table(source, "monthly", monthly, ["year", "month", "month_name", "value"], unit, places))
        elif source_id == "noaa_precip":
            rows = [{"year": int(item["Date"][:4]), "value": _number(item["Value"])} for item in records]
        else:
            fields.append("uncertainty")
            rows = [{"year": int(item["year"]), "value": _number(item["mean"]), "uncertainty": _number(item["unc"])} for item in records]
    if years:
        rows = [row for row in rows if row["year"] in years]
    rows.sort(key=lambda row: (row["year"], str(row.get("country", row.get("region", "")))))
    table = _table(source, "annual", rows, fields, unit, places)
    tables = [table, *extra_tables]
    for candidate in tables:
        if not candidate["rows"]:
            raise ValueError(f"{source_id} has no observations for the requested scope")
        missing = years - set(candidate["scope"]["years"])
        if missing:
            raise ValueError(f"{source_id} lacks complete {candidate['id'].split('_')[-1]} observations for requested years {sorted(missing)}; no years were substituted")
        if candidate["id"].endswith("_monthly") and years:
            for year in years:
                months = {row["month"] for row in candidate["rows"] if row["year"] == year}
                if months != set(range(1, 13)):
                    raise ValueError(f"{source_id} lacks a complete monthly record for {year}; missing months are never imputed")
        if source_id.startswith("wb_"):
            expected = years or set(candidate["scope"]["years"])
            for country in places:
                present = {r["year"] for r in candidate["rows"] if r["country"] == country}
                if expected - present:
                    raise ValueError(f"{source_id} lacks {country} observations for {sorted(expected - present)}")
    return tables, notes



def _supplied_source_date(source: dict[str, Any]) -> None:
    """Freeze a real receipt date without inventing an observation/source date."""
    explicit = []
    for field in ("retrieved_at", "retrieved_date"):
        if field not in source or source[field] is None:
            continue
        value = source[field]
        if not isinstance(value, str):
            raise ValueError("Explicit source dates must be ISO dates or timestamps")
        try:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                parsed = date.fromisoformat(value)
            elif re.match(r"^\d{4}-\d{2}-\d{2}T", value):
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
            else:
                raise ValueError("Unsupported date syntax")
        except ValueError as exc:
            raise ValueError(f"Source {field} must be a valid ISO calendar date or timestamp") from exc
        explicit.append((field, value, parsed))
    if explicit:
        if len({parsed for _, _, parsed in explicit}) > 1:
            raise ValueError("Explicit source retrieved_at and retrieved_date disagree")
        if source.get("retrieved_at") is None:
            source["retrieved_at"] = explicit[0][1]
        return
    source["retrieved_at"] = datetime.now(timezone.utc).date().isoformat()
    source["date_kind"] = "received"
    note = (
        "Date records when RiskScribe received the user-supplied data in UTC; "
        "it is not an observation date or the original publisher retrieval date."
    )
    prior = source.get("notes") or ""
    if not isinstance(prior, str):
        raise ValueError("Source notes must be text")
    source["notes"] = f"{prior.rstrip()} {note}".strip()

def _supplied_tables(supplied: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tables = []
    for index, original in enumerate(supplied, 1):
        if not isinstance(original, dict):
            raise ValueError("Each supplied table must be an object")
        table = copy.deepcopy(original)
        if "id" in table and (not isinstance(table["id"], str) or not table["id"].strip()):
            raise ValueError("Table IDs must be nonempty strings")
        rows = table.get("rows")
        if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) and row for row in rows):
            raise ValueError("Each supplied table requires nonempty object rows")
        names = list(dict.fromkeys(key for row in rows for key in row))
        if not all(isinstance(name, str) and name for name in names):
            raise ValueError("Column names must be nonempty strings")
        for row in rows:
            for value in row.values():
                if not isinstance(value, (str, int, float, bool, type(None))):
                    raise ValueError("Table cells must be scalar values")
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError("Table cells cannot contain NaN or infinity")
        if not any(isinstance(value, (int, float)) and not isinstance(value, bool) for row in rows for value in row.values()):
            raise ValueError("A chart evidence table needs at least one numeric measurement")
        columns = table.get("columns")
        if not columns:
            columns = [{"name": name, "type": "number" if all(isinstance(row.get(name), (int, float)) and not isinstance(row.get(name), bool) for row in rows if row.get(name) is not None) else "string"} for name in names]
        elif all(isinstance(column, str) for column in columns):
            columns = [{"name": name, "type": "number" if all(isinstance(row.get(name), (int, float)) and not isinstance(row.get(name), bool) for row in rows if row.get(name) is not None) else "string"} for name in columns]
        if not isinstance(columns, list) or not all(isinstance(c, dict) and c.get("name") in names and c.get("type") in {"number", "string", "date", "boolean"} for c in columns):
            raise ValueError("columns must describe existing fields and supported types")
        if set(names) != {column["name"] for column in columns}:
            raise ValueError("Declared columns must cover every supplied field")
        if len(columns) != len({column["name"] for column in columns}):
            raise ValueError("Supplied column names must be unique")
        for column in columns:
            column.setdefault("unit", "")
            if not isinstance(column["unit"], str):
                raise ValueError("Column units must be strings; use an empty string when unspecified")
            if column["type"] == "number" and any(row.get(column["name"]) is not None and (isinstance(row[column["name"]], bool) or not isinstance(row[column["name"]], (int, float))) for row in rows):
                raise ValueError(f"Numeric column {column['name']} contains a nonnumeric value")
        source = table.get("source") or {}
        if not isinstance(source, dict):
            raise ValueError("A supplied table's source must be an object")
        source.setdefault("id", f"user_source_{table.get('id') or index}")
        source.setdefault("title", "User-supplied data")
        if not isinstance(source["id"], str) or not source["id"].strip():
            raise ValueError("Source IDs must be nonempty strings")
        if not source.get("url"):
            source["url"] = f"urn:riskscribe:user-supplied:{source['id']}"
        source.setdefault("publisher", "User-supplied")
        _supplied_source_date(source)
        source.setdefault("snapshot_sha256", hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest())
        if not all(isinstance(source[field], str) for field in ("title", "url", "publisher", "snapshot_sha256")):
            raise ValueError("Source receipt title, URL, publisher and hash must be strings")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", source["snapshot_sha256"]):
            raise ValueError("Source snapshot_sha256 must be a 64-character hexadecimal SHA-256")
        # A caller-supplied label must not impersonate verified snapshot provenance.
        source["provenance"] = "user_supplied"
        table.update({"id": table.get("id") or f"user_table_{index}", "title": table.get("title") or f"Supplied table {index}", "columns": columns, "source": source, "source_ids": [source["id"]]})
        if not isinstance(table["id"], str) or not table["id"].strip():
            raise ValueError("Table IDs must be nonempty strings")
        tables.append(table)
    if len({table["id"] for table in tables}) != len(tables):
        raise ValueError("Supplied table IDs must be unique")
    receipts: dict[str, dict[str, Any]] = {}
    for table in tables:
        source = table["source"]
        receipt = {key: source.get(key) for key in ("title", "url", "publisher", "retrieved_at", "snapshot_sha256")}
        if source["id"] in receipts and receipts[source["id"]] != receipt:
            raise ValueError(f"Conflicting source receipts for {source['id']}; use distinct source IDs or one consistent original-source receipt")
        receipts[source["id"]] = receipt
    return tables

def _supplied_scope_notes(
    tables: list[dict[str, Any]], request: str,
    years: list[int] | None, geography: list[str] | None,
) -> list[str]:
    """Verify explicit scope without modifying caller-supplied observations."""
    requested_years = _requested_years(request, years)
    requested_places = _geographies(request, geography)
    notes: list[str] = []
    observed_years: set[int] = set()
    observed_places: set[str] = set()
    unknown_years = []
    unknown_places = []

    def place_key(value: str) -> str:
        return next((_normalized(name) for name, aliases in COUNTRIES.items()
                     if any(_normalized(value) == _normalized(alias) for alias in aliases)),
                    _normalized(value))

    for table in tables:
        scope = table.get("scope") or {}
        if not isinstance(scope, dict):
            raise ValueError("Supplied table scope must be an object with years/geography")
        table_years: set[int] = set()
        temporal_fields = [column["name"] for column in table["columns"]
                           if column["name"].lower() in {
                               "year", "date", "timestamp", "observed_at",
                               "release_year", "observation_period", "event_date",
                           }]
        if temporal_fields:
            for row in table["rows"]:
                matches = [re.search(rf"\b({YEAR_PATTERN})\b", str(row.get(field, "")))
                           for field in temporal_fields]
                match = next((match for match in matches if match), None)
                if match is None and requested_years:
                    raise ValueError(f"Table {table['id']} has rows without a verifiable observation year")
                if match:
                    table_years.add(int(match[1]))
        metadata_years = scope.get("years")
        if metadata_years is not None:
            declared = _requested_years("", metadata_years)
            if table_years and table_years != declared:
                raise ValueError(f"Table {table['id']} year metadata conflicts with its observations")
            table_years = declared
        if table_years:
            observed_years.update(table_years)
        else:
            unknown_years.append(table["id"])
        spatial_fields = [column["name"] for column in table["columns"]
                          if column["name"].lower() in {"country", "geography", "location", "region", "county", "state"}]
        table_places = {place_key(str(row[field])) for row in table["rows"]
                        for field in spatial_fields if row.get(field)}
        metadata_places = scope.get("geography")
        if isinstance(metadata_places, str):
            metadata_places = [metadata_places]
        if metadata_places is not None:
            if not isinstance(metadata_places, list) or not all(isinstance(place, str) for place in metadata_places):
                raise ValueError("Scope geography must be a place-name string or list")
            declared_places = {place_key(place) for place in metadata_places}
            # A country-level metadata label can legitimately contain counties,
            # but it must not contradict a field explicitly named country.
            if any(field.lower() == "country" for field in spatial_fields) and table_places and table_places != declared_places:
                raise ValueError(f"Table {table['id']} geography metadata conflicts with its observations")
            table_places.update(declared_places)
        if table_places:
            observed_places.update(table_places)
        else:
            unknown_places.append(table["id"])

    if requested_years:
        if observed_years and observed_years != requested_years:
            raise ValueError(
                f"Supplied observation years {sorted(observed_years)} conflict with requested years "
                f"{sorted(requested_years)}. Supply a table matching that period; original rows were not changed."
            )
        if unknown_years:
            notes.append("Requested observation years could not be verified for supplied tables "
                         + ", ".join(unknown_years) + "; add an observation-year column or scope.years.")
    if requested_places:
        wanted = {place_key(place) for place in requested_places}
        if observed_places and not wanted.issubset(observed_places):
            raise ValueError(
                "Supplied geography does not cover the requested places "
                + ", ".join(sorted(wanted - observed_places))
                + ". Supply matching geographic evidence; original rows were not changed."
            )
        if observed_places - wanted:
            raise ValueError("Supplied tables also contain places outside the requested geography. "
                             "Supply a table matching that scope; original rows were not changed.")
        if unknown_places:
            notes.append("Requested geography could not be verified for supplied tables "
                         + ", ".join(unknown_places) + "; add a geographic column or scope.geography.")
    return notes


def resolve_evidence(
    request: str,
    supplied_tables: list[dict[str, Any]] | None = None,
    *,
    source_ids: list[str] | None = None,
    years: list[int] | None = None,
    geography: list[str] | None = None,
    retrieval_plan: list[dict[str, Any]] | None = None,
    entities: dict[str, Any] | None = None,
    retriever: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return ready evidence or actionable needs_data, never example fallback.

    ``source_ids``, ``years`` and ``geography`` may come from validated intake.
    Explicit years are individual years (expand ranges before calling). A legacy
    retrieval plan is used only with a caller-injected, explicitly configured
    ``retriever``. We intentionally do not auto-import the old DB router because
    it reads .env files and tries fallback hosts/default credentials.
    """
    notes: list[str] = []
    tables: list[dict[str, Any]] = []
    try:
        if supplied_tables is not None:
            if not isinstance(supplied_tables, list) or not supplied_tables:
                raise ValueError("Supply at least one nonempty table with numeric values")
            tables = _supplied_tables(supplied_tables)
            notes.append("Using user-supplied values as provided; source authenticity was not independently verified.")
        elif retriever is not None and retrieval_plan:
            try:
                retrieved = retriever(retrieval_plan, entities or {}, limit=10000)
            except Exception as exc:
                raise ValueError("The configured connector could not retrieve observations; check its configuration or supply a table") from exc
            if not isinstance(retrieved, dict):
                raise ValueError("The configured connector must return a retrieval-result object")
            for target_id, payload in (retrieved.get("targets") or {}).items():
                if payload.get("status") != "ok" or not payload.get("records"):
                    raise ValueError(f"Configured retrieval target {target_id} did not return observations")
                tables.append({"id": target_id, "title": target_id.replace("_", " "), "rows": payload["records"], "source": payload.get("source") or {"id": target_id, "title": "Configured data connector"}})
            tables = _supplied_tables(tables)
            if not tables:
                raise ValueError("The configured retrieval plan returned no tables")
            for table in tables:
                table["source"]["provenance"] = "configured_connector"
            notes.append("Retrieved through the caller's explicitly configured connector; no credential discovery was performed by this resolver.")
        else:
            selected = _select_sources(request, source_ids)
            if not selected:
                raise ValueError("No matching public snapshot. Supply a table with numeric observations and source details, or request NOAA atmospheric gases, NASA temperature anomalies, selected-country population/forest area, or contiguous-U.S. precipitation.")
            if re.search(r"\b(?:latest|current|today|now|real.time|live)\b", request, re.I) and not re.search(r"\b(?:snapshot|archived|frozen)\b", request, re.I):
                raise ValueError("This resolver has dated snapshots, not live data. Supply a current table or explicitly request the frozen snapshot.")
            if re.search(r"\b(?:forecast|forecasts|projected|projection|future)\b", request, re.I):
                raise ValueError("These snapshots contain observed historical measurements, not forecasts or projections. Supply the requested projection data.")
            if re.search(r"\b(?:daily|hourly|weekly)\b", request, re.I):
                raise ValueError("The public snapshots contain annual observations, plus NASA monthly anomalies. Supply data at the requested temporal resolution.")
            if re.search(r"\b(?:monthly|months)\b", request, re.I) and "nasa_global" not in selected:
                raise ValueError("Monthly observations are only available for NASA global temperature anomalies. Supply monthly data for the requested topic.")
            if years is None and re.search(r"\b(?:last|past|next)\s+(?:\d+|few|several|ten|twenty)\s+years?\b|\bsince\s+(?:18|19|20)\d{2}\b", request, re.I):
                raise ValueError("Specify an explicit start and end year; dated snapshots cannot silently resolve an open-ended or relative time period.")
            requested_years = _requested_years(request, years)
            places = _geographies(request, geography)
            for source_id in selected:
                if source_id not in _catalog():
                    raise ValueError(f"Unknown source ID {source_id}; use available_sources() to inspect supported evidence")
                source_places, error = _scope_check(source_id, request, places)
                if error:
                    raise ValueError(error)
                source_tables, source_notes = _load_snapshot(source_id, request, requested_years, source_places)
                tables.extend(source_tables)
                notes.extend(source_notes)
            if not requested_years:
                notes.append("No observation years were specified; returned all complete observations available in each dated snapshot. Table scope lists the actual years.")
        if supplied_tables is not None or (retriever is not None and retrieval_plan):
            notes.extend(_supplied_scope_notes(tables, request, years, geography))
    except (ValueError, TypeError, KeyError, OSError, csv.Error) as exc:
        return {"status": "needs_data", "tables": [], "sources": [], "evidence_notes": [str(exc)], "available_sources": available_sources()}
    sources = list({table["source"]["id"]: table["source"] for table in tables}.values())
    return {"status": "ready", "tables": tables, "sources": sources, "evidence_notes": notes}
