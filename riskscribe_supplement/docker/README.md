# ClearVis Docker Data

The bundled PostGIS service contains the frozen `flai` schema and records used
by the final pipeline. On the first start, Docker executes:

1. `init/00_extensions.sql` to enable PostGIS.
2. `init/10_flai_seed.sql` to create and populate the `flai` schema.

The expected row counts and seed checksum are recorded in
`data_manifest.json`. The runtime preflight verifies the required tables and
reports whether the active database exactly matches this snapshot.

The named volume preserves the initialized database across restarts. Removing
that volume is an explicit destructive operation and is not part of the normal
setup or run scripts.
