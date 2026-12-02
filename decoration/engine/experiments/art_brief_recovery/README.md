# Execution recovery for the actual-blueprint comparison

This supervisor continues the interrupted OpenAI/Claude comparison on the same
20 canonical inputs. It does not introduce a different layout method.

The generation input is the actual rendered infographic plus a grounded written
brief. The brief describes the topic, thematic scenery, palette, and approximate
reading areas. Generated artwork must omit native text, numbers, labels, chart
marks, and axes. The local pipeline preserves and renders the native content.

The preserved controller still chooses Route A or Route B. Route A detects quiet
surfaces and jointly fits native blocks near their anchors. Route B plans an
expanded canvas before artwork generation and translates intact native groups
at scale one. Their original fitting, routing, and diagnostic policies are reused.

The supplemental execution fixes are:

- Recover valid completed art-direction responses that were rejected solely by
  creative-prose limits or supplementary color names. Exact grounding, required
  schemas, primary palette parsing, and native preservation remain checked.
- Make the existing `target_planner` module visible to CPU child processes.
- Preserve incomplete CPU directories and retry those CPU operations in fresh
  sibling directories. Completed cached operations remain unchanged.
- Skip any preparation request with an uncertain response. It consumes its
  existing preparation slot; that request is never automatically resubmitted.
- Separate successful fitting, planned Route B placement, and fallback exports
  in the stage gallery. Diagnostic passes do not establish aesthetic quality.

The Word methodology, preserved source files, completed API responses, existing
paintings, and already successful exports are not edited. The interrupted state
is copied before failed jobs are reopened. A separate source/configuration
manifest is frozen before further calls.

The initial artwork-preparation allowance remains at most two candidates per
Route A case, with the second conditional on the first failing fitting. This is
recorded separately from the documented maximum of one eligible seam repair.
Three or more unresolved native components escalate to Route B before a seam.
No VLM review controls execution.

The live `FULL_PIPELINE_GALLERY.html` presents original native content, the
background actually used, and the final composite. It refreshes every 20 seconds
while the controller is active. Failure exports remain visible and labelled.

Run from CMD, using the workspace Python:

```bat
python -u Clearvis_pipeline/experiments/art_brief_recovery/runner.py --allow-api-calls
```

Do not start another controller while `.controller.lock` exists. This supervisor
requires its recorded offline regression receipt before dispatch.
