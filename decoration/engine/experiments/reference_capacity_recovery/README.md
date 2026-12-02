# Supplemental CPU scheduling recovery

The original reference-capacity comparison stopped advancing after two Claude
renderers each held one of two global CPU slots and then requested another slot
inside the provider renderer. This is an implementation deadlock, unrelated to
artwork quality, fitting feasibility, API credit, or canonical input content.

This separate supervisor installs a thread-reentrant capacity limiter before
starting workers. Nested calls on one thread share a slot. Independent threads
still share a maximum of two CPU slots. The original runner, provider code,
model prompts, content, fitting/contrast checks, and two-round recovery policy
remain byte-identical and are verified against their original freeze.

The recovery has its own immutable source/configuration/environment manifest.
Both original and supplemental freezes are checked before provider dispatch.
The interruption and the scheduling correction are explicitly recorded; the
run must not be described as one uninterrupted execution.

Same absolute output paths retain the saved request bindings. All completed
terminal jobs are skipped after checking export hashes. Completed text, raster,
and seam responses are reused from their one-dispatch ledgers. An uncertain
request prevents recovery instead of being dispatched again. Pending-stage
cache metadata may be updated on replay; completed requests and native results
are checked against a pre-recovery hash baseline.

Offline tests include the actual original Claude generator-to-renderer call
path with two simultaneous outer slot holders, bounded four-worker progress,
exception/ownership accounting, cache tamper/uncertainty checks, and terminal
job reuse. All model endpoints are replaced with offline fixtures in tests.

The controlled stop helper only stops the identified stalled controller and
its scoped watchdog after verifying the timing evidence and process identities.
The user terminal and unrelated Python/Chromium processes are outside its scope.

Preparation (zero API calls):

```powershell
& .\Clearvis_pipeline\.venv-local-sdxl\Scripts\python.exe .\Clearvis_pipeline\experiments\reference_capacity_recovery\recovery.py
```

After the verified controller has stopped, resume using the same command with
`--allow-api-calls`. Do not run the original runner a second time in parallel.
New calls are only the unfinished stages already allowed by the existing
per-case protocol, with Gemini excluded.
