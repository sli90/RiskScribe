# LayoutBank 20-Case Text-Aesthetics Evaluation

## Question

Can the Phase 5 review loop make text presentation feel less like an
engineering diagram while retaining the original infographic's selected
content, statistical values, layout identity, and region order?

## Cases

`selection.json` freezes 20 directory names drawn from the root `36_cases`
collection. The collection currently contains 53 directories despite its
name. Only the names are reused; previous generated drafts and reviews are not
inputs to this evaluation.

Each name selects:

1. the bundled OCR requirement in `evaluations/layoutbank82/requirements`;
2. the filename-matched LayoutBank document;
3. the corresponding human-original comparison image.

## New Review Behavior

Claude performs an explicit text-aesthetic pass. It may report:

- generic or poorly paired fonts;
- weak headline/body hierarchy;
- monotonous text colors;
- repeated opaque white text boxes;
- rigid borders or reading surfaces detached from the visual theme.

Actionable `minor` text-aesthetic findings are promoted to the existing
`aesthetic_integration` gate. The deterministic coordinator may then authorize
GPT to change only:

- typography tokens;
- palette and text/surface color relationships;
- reading-surface material, silhouette, and framing.

GPT cannot change, remove, reorder, shorten, or paraphrase the selected text.
Numbers, labels, sources, charts, maps, LayoutBank document identity, region
order, and topology remain locked. Each repaired draft is re-rendered and
revalidated, with at most two review rounds.

## Run

From `Clearvis_pipeline`:

```powershell
.\scripts\evaluation\run_layoutbank20_text_aesthetics.ps1 `
  -LayoutBankRoot "..\RiskCribe\LayoutBank"
```

Use `-Force` only to replace an existing output directory. The default result
directory is `outputs/layoutbank20_text_aesthetics_v1`.

## Results

The runner writes the normal per-case audit artifacts and gallery. The
experiment summarizer additionally writes:

- `TEXT_AESTHETIC_RESULTS.json`
- `TEXT_AESTHETIC_RESULTS.md`
- `TEXT_AESTHETIC_GALLERY.html`

The summary distinguishes findings, authorized repairs, provider calls,
selected rounds, final status, and immutable-content retention. A case is not
counted as improved merely because GPT ran; the selected result must also pass
the post-revision locks.
