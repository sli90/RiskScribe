# Public evidence snapshots

These eight files are byte-for-byte copies of the public downloads used by the
twenty RiskScribe arXiv development cases. `source_catalog.json` records the
publisher, public URL, retrieval date (2026-11-25), units, coverage, limitations,
and SHA-256 of each raw file. `research_cases.json` maps all twenty authored
questions to their source IDs. These are development cases, not user submissions.

The resolver verifies each file against its original checksum before parsing.
It retains observations and units without inventing data, imputing missing
values, or turning concentration into emissions. World Bank data are CC BY 4.0;
their underlying providers and NASA citation guidance are in the catalog.

The snapshots are historical evidence, not a promise of live or latest data.
The resolver makes no network requests, reads no environment or credential files,
and does not activate the legacy Postgres router. An application may inject an
explicitly configured connector; unsupported requests require supplied evidence.
