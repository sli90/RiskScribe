# Queued execution-cache continuation

This separate controller waits for the current actual-blueprint controller to
exit normally, for its scoped child processes to finish, and for all durable
model ledgers and dispatch locks to settle. It performs no process control.
Two consecutive idle checks are required before resuming.

The original `art_brief_recovery` supervisor remains the workflow implementation.
Only its newly loaded CPU helper's cache-directory selection is replaced in this
separate process. A completed CPU cache is reused only if its action and payload
match. A changed request runs in a fresh `_payload_recovery_NN` sibling instead
of overwriting old results or throwing from a stale fallback cache.

The original model adapters, routes, fitter, chart geometry, native preservation,
contrast checks, preparation allowance, and single eligible seam allowance are
unchanged. Completed API responses remain reusable; uncertain requests remain
consumed and are never automatically retried. Invalid completed model outputs
retain their recorded failure and do not gain extra generation calls.

The new source is hash-bound when entering the queue. Before paid work, the
continuation verifies the previous supplemental freeze and includes its own
source, policy, queue binding, previous manifest, and historical calibration
input in the new supplemental freeze.

Outputs continue in the same actual-blueprint run directory. The independent
control/audit directory is `outputs/actual_blueprint_execution_recovery_20261129_v2`.
`QUEUE_STATUS.json` reports whether the old controller, child processes, or
model journals still prevent continuation. An offline regression receipt must
pass before the preserved supervisor can make any model call.

Queue from CMD:

```bat
python -u -B Clearvis_pipeline/experiments/execution_cache_continuation/runner.py --queue --allow-api-calls
```

Run this command once. It waits without terminating, suspending, or modifying
the existing controller.
