"use client";

import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import { ArrowDownToLine, ArrowRight, Check, FileJson, FileText, LoaderCircle, TriangleAlert } from "lucide-react";
import { isRecord, parseSourceTables, RUN_STATUSES, STATUS_LABELS } from "@/lib/arxiv-types";
import type { DecorationResult, Orientation, VerifiedRun } from "@/lib/arxiv-types";
import { withBase } from "@/lib/utils";
import styles from "./requirement-app.module.css";

const EXAMPLE = "Create a brief for a general audience showing how global temperature anomalies have changed over time. Use available NASA data, highlight the overall trend, and include a concise takeaway and source citation.";
const SOURCE_EXAMPLE = JSON.stringify([{
  id: "annual", title: "Annual observations",
  columns: [{ name: "year", type: "number", unit: "year" }, { name: "value", type: "number", unit: "mm" }],
  rows: [{ year: 2022, value: 120 }, { year: 2023, value: 145 }, { year: 2024, value: 132 }],
  source: { title: "My measurements", publisher: "User supplied" },
}], null, 2);
const ARTIFACT_LABELS: Record<string, string> = {
  manifest: "Content manifest", handoff: "Handoff", ledger: "Run ledger", evidence: "Source evidence",
  verification: "Verification report", chart_selection: "Chart selection",
  measurement: "Measurement report", retrieval: "Source retrieval", selection: "Layout selection",
};

function isArtifactUrls(value: unknown): boolean {
  return isRecord(value) && Object.values(value).every((url) =>
    typeof url === "string" && url.startsWith(withBase("/api/renders/arxiv/")));
}

function isRun(value: unknown): value is VerifiedRun {
  return isRecord(value) && RUN_STATUSES.includes(value.status as VerifiedRun["status"]) &&
    typeof value.message === "string" && isArtifactUrls(value.artifact_urls);
}

function isDecoration(value: unknown): value is DecorationResult {
  return isRecord(value) && value.model === "gpt" &&
    (value.status === "completed" || value.status === "completed_with_warnings" || value.status === "failed") &&
    (value.message === undefined || typeof value.message === "string") && isArtifactUrls(value.artifact_urls);
}

export function RequirementApp() {
  const [requirement, setRequirement] = useState("");
  const [orientation, setOrientation] = useState<Orientation>("portrait");
  const [sourceText, setSourceText] = useState("");
  const [fileName, setFileName] = useState("");
  const [includeArtwork, setIncludeArtwork] = useState(true);
  const [running, setRunning] = useState(false);
  const [decorating, setDecorating] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [result, setResult] = useState<VerifiedRun | null>(null);
  const [decoration, setDecoration] = useState<DecorationResult | null>(null);
  const [inputError, setInputError] = useState("");
  const [showOriginal, setShowOriginal] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [runOrientation, setRunOrientation] = useState<Orientation>("portrait");
  const abortRef = useRef<AbortController | null>(null);
  const busy = running || decorating;

  useEffect(() => () => abortRef.current?.abort(), []);
  useEffect(() => {
    if (!running && !decorating) return;
    const start = Date.now();
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [running, decorating]);

  async function uploadSource(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setInputError("");
    try {
      if (file.size > 1.9 * 1024 * 1024) throw new Error("Choose a source JSON file smaller than 1.9 MB.");
      const text = await file.text();
      parseSourceTables(JSON.parse(text));
      setSourceText(text);
      setFileName(file.name);
    } catch (error) {
      setInputError(error instanceof SyntaxError ? "The source file is not valid JSON." : (error as Error).message);
    }
    event.target.value = "";
  }

  async function decorateRun(runId: string) {
    setDecoration(null);
    setShowOriginal(false);
    setDecorating(true);
    setElapsed(0);
    try {
      const response = await fetch(withBase("/api/decorate"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: runId, model: "gpt" }),
        cache: "no-store",
      });
      const body: unknown = await response.json();
      if (!isDecoration(body)) throw new Error("Unexpected decoration result");
      setDecoration(body);
    } catch {
      setDecoration({
        status: "failed", model: "gpt", artifact_urls: {},
        message: "The artwork result could not be retrieved. A job that already started may still be running.",
      });
    } finally {
      setDecorating(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setInputError("");
    setResult(null);
    setDecoration(null);
    setShowOriginal(false);
    setPreviewError("");
    let tables;
    try {
      if (sourceText.trim()) tables = parseSourceTables(JSON.parse(sourceText));
    } catch (error) {
      setInputError(error instanceof SyntaxError ? "Source tables are not valid JSON. Correct the JSON or leave the optional field empty." : (error as Error).message);
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setRunning(true);
    setElapsed(0);
    setRunOrientation(orientation);
    let verifiedRunId: string | undefined;
    try {
      const response = await fetch(withBase("/api/run"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request: requirement.trim(), orientation, ...(tables ? { tables } : {}) }),
        signal: controller.signal,
        cache: "no-store",
      });
      const body: unknown = await response.json();
      controller.signal.throwIfAborted();
      if (!isRun(body)) throw new Error("The server returned an unexpected response. No verified SVG is available.");
      setResult(body);
      if (includeArtwork && body.status === "completed" && body.artifact_urls.svg) verifiedRunId = body.run_id;
    } catch (error) {
      const message = error instanceof Error && error.name === "AbortError"
        ? "The run was cancelled."
        : error instanceof Error ? error.message : "The run could not reach the server.";
      setResult({ status: "error", message, artifacts: {}, artifact_urls: {} });
    } finally {
      abortRef.current = null;
      setRunning(false);
    }
    if (verifiedRunId) await decorateRun(verifiedRunId);
  }

  const completed = result?.status === "completed" && Boolean(result.artifact_urls.svg);
  const decoratedAssets = decoration?.status === "failed" ? null : decoration?.artifact_urls;
  const decoratedPreview = decoratedAssets?.png || decoratedAssets?.svg;
  const previewUrl = showOriginal ? result?.artifact_urls.svg : decoratedPreview || result?.artifact_urls.svg;
  const reportLinks = Object.entries(result?.artifact_urls ?? {}).filter(([key]) => key !== "svg" && key !== "png");
  const minutes = `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}`;

  return (
    <div className={styles.app}>
      <header className={styles.header}>
        <a className={styles.brand} href={withBase("/")} aria-label="RiskScribe home">
          <span className={styles.brandMark} aria-hidden="true">R</span>
          <span>RiskScribe</span>
        </a>
        <span className={styles.headerNote}>Evidence into understanding</span>
      </header>

      <main className={styles.main}>
        <div className={styles.intro}>
          <p className={styles.eyebrow}>A clear brief starts here</p>
          <h1>Your requirement.<br /><span>A verified infographic.</span></h1>
          <p>Describe what you want to communicate. RiskScribe finds the evidence, chooses the charts, and fits the story to your canvas.</p>
        </div>

        <div className={styles.workspace}>
          <section className={styles.inputPanel} aria-labelledby="requirement-heading">
            <div className={styles.sectionHeading}>
              <span className={styles.sectionNumber}>01</span>
              <h2 id="requirement-heading">Define your brief</h2>
            </div>
            <form onSubmit={submit}>
              <fieldset disabled={busy} className={styles.fields}>
                <label className={styles.label} htmlFor="requirement">What should your infographic explain?</label>
                <textarea
                  id="requirement" className={styles.requirement} value={requirement}
                  onChange={(event) => setRequirement(event.target.value)} required minLength={1} maxLength={12000}
                  placeholder="Describe the topic, place, audience, and comparison you have in mind…"
                  aria-describedby="requirement-help"
                />
                <div className={styles.fieldHelp} id="requirement-help">
                  <span>A few sentences are enough.</span>
                  <button type="button" className={styles.textButton} onClick={() => setRequirement(EXAMPLE)}>Try an example <ArrowRight size={13} /></button>
                </div>

                <fieldset className={styles.canvasField}>
                  <legend className={styles.label}>Canvas</legend>
                  <div className={styles.canvases}>
                    {(["portrait", "landscape"] as const).map((value) => (
                      <label key={value} className={`${styles.canvasChoice} ${orientation === value ? styles.canvasSelected : ""}`}>
                        <input type="radio" name="orientation" value={value} checked={orientation === value} onChange={() => setOrientation(value)} />
                        <span aria-hidden="true" className={`${styles.canvasIcon} ${value === "landscape" ? styles.landscapeIcon : ""}`} />
                        <span><strong>{value === "portrait" ? "Portrait" : "Landscape"}</strong><small>{value === "portrait" ? "Vertical brief" : "Wide presentation"}</small></span>
                        {orientation === value && <Check size={16} className={styles.canvasCheck} aria-hidden="true" />}
                      </label>
                    ))}
                  </div>
                </fieldset>

                <details className={styles.sources}>
                  <summary>Supply your own source tables <span>Optional</span></summary>
                  <p>Leave this empty to use available sources. To supply data, paste a JSON array of source table objects or upload a JSON file.</p>
                  <label className={styles.upload}>
                    <FileJson size={16} /> {fileName || "Upload source JSON"}
                    <input type="file" accept=".json,application/json" onChange={uploadSource} aria-label="Upload source table JSON" />
                  </label>
                  <label className={styles.srOnly} htmlFor="source-tables">Source tables JSON</label>
                  <textarea id="source-tables" className={styles.sourceInput} value={sourceText} onChange={(event) => { setSourceText(event.target.value); setFileName(""); }} placeholder={SOURCE_EXAMPLE} spellCheck={false} />
                  <p className={styles.sourceHint}>Preserve each table’s column definitions, units, and source metadata. The run will report missing or invalid data.</p>
                  {sourceText && <button type="button" className={styles.textButton} onClick={() => { setSourceText(""); setFileName(""); }}>Clear source tables</button>}
                </details>
                <div className={styles.artworkChoice}>
                  <label><input type="checkbox" checked={includeArtwork} onChange={(event) => setIncludeArtwork(event.target.checked)} aria-describedby="artwork-help" /> Include artwork</label>
                  <p id="artwork-help">GPT Image 2 generates artwork after verification. API charges may apply.</p>
                </div>
              </fieldset>
              {inputError && <p className={styles.inputError} role="alert"><TriangleAlert size={16} />{inputError}</p>}
              <button type="submit" className={styles.submit} disabled={busy || !requirement.trim()}>
                {busy ? <><LoaderCircle className={styles.spinner} size={18} /> {decorating ? "Adding artwork" : "Building your infographic"}</> : <>Generate infographic <ArrowRight size={18} /></>}
              </button>
              <p className={styles.submitNote}>Charts and layout are selected automatically. Every completed SVG includes its content manifest and verification record.</p>
            </form>
          </section>

          <section className={styles.outputPanel} aria-labelledby="output-heading" aria-busy={running}>
            <div className={styles.outputHeading}>
              <div className={styles.sectionHeading}><span className={styles.sectionNumber}>02</span><h2 id="output-heading">Your infographic</h2></div>
              <span className={`${styles.statusPill} ${completed ? styles.verified : ""}`}>{running ? "In progress" : decorating ? "Adding artwork" : completed ? "Verified" : result ? "Needs attention" : "Ready when you are"}</span>
            </div>

            {running ? (
              <div className={styles.emptyState} role="status">
                <LoaderCircle size={32} className={styles.spinner} />
                <h3>Building from the evidence</h3>
                <p>Your requirement is being checked, chart options evaluated, and the layout measured. This can take several minutes.</p>
                <span className={styles.timer}>{minutes} elapsed</span>
                <button type="button" className={styles.textButton} onClick={() => abortRef.current?.abort()}>Cancel run</button>
              </div>
            ) : completed && result ? (
              <div>
                <div className={styles.successLine}><Check size={16} /><span>{result.message}</span></div>
                {decorating && (
                  <div className={styles.artworkStatus} role="status">
                    <LoaderCircle className={styles.spinner} size={16} aria-hidden="true" />
                    <span>Generating artwork. The verified original is available below.</span>
                    <span className={styles.artworkElapsed} aria-hidden="true">{minutes} elapsed</span>
                  </div>
                )}
                {decoration && decoration.status !== "completed" && (
                  <div className={`${styles.artworkStatus} ${styles.artworkWarning}`} role="alert">
                    <TriangleAlert size={16} aria-hidden="true" />
                    <div>
                      <strong>{decoration.status === "failed" ? "Artwork could not be added" : "Artwork completed with warnings"}</strong>
                      <p>{decoration.message || (decoration.status === "failed"
                        ? "The verified original is available below."
                        : "Review the decorated result and the verified original below.")}</p>
                      {decoration.status === "failed" && result.run_id && (
                        <button type="button" className={styles.textButton} onClick={() => { if (!busy && result.run_id) void decorateRun(result.run_id); }}>Retry artwork</button>
                      )}
                    </div>
                  </div>
                )}
                {decoratedPreview && (
                  <button type="button" className={`${styles.textButton} ${styles.previewToggle}`} aria-controls="infographic-preview" onClick={() => setShowOriginal(!showOriginal)}>
                    {showOriginal ? "Show with artwork" : "Show verified original"}
                  </button>
                )}
                <div id="infographic-preview" className={`${styles.preview} ${runOrientation === "landscape" ? styles.widePreview : ""}`}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img key={previewUrl} src={previewUrl} alt={decoratedPreview && !showOriginal ? "Infographic with generated artwork" : "Verified original infographic"} onError={() => setPreviewError(previewUrl || "")} />
                  {previewError && previewError === previewUrl && <p role="alert">The preview could not load. Use the download links below to inspect the result.</p>}
                </div>
                <div className={styles.downloads}>
                  {decoratedAssets?.svg && <a className={styles.download} href={decoratedAssets.svg} download="riskscribe-decorated.svg"><ArrowDownToLine size={17} /> Decorated SVG</a>}
                  {decoratedAssets?.png && <a className={styles.download} href={decoratedAssets.png} download="riskscribe-decorated.png"><ArrowDownToLine size={17} /> Decorated PNG</a>}
                  <a className={styles.download} href={result.artifact_urls.svg} download="riskscribe-infographic.svg"><ArrowDownToLine size={17} /> {decorating || decoration ? "Verified SVG" : "Download SVG"}</a>
                  {!busy && !decoration && result.run_id && (
                    <button type="button" className={styles.download} aria-describedby="artwork-help" onClick={() => { if (result.run_id) void decorateRun(result.run_id); }}>Decorate infographic</button>
                  )}
                </div>
              </div>
            ) : result ? (
              <div className={styles.failureState} role="alert">
                <TriangleAlert size={28} />
                <h3>{STATUS_LABELS[result.status]}</h3>
                <p>{result.message}</p>
                {result.error_code && <code>{result.error_code}</code>}
                <p className={styles.failureHelp}>{result.status === "configuration_error" ? "Configure the server, then submit this brief again." : "Review your requirement or source tables, then run again."}</p>
              </div>
            ) : (
              <div className={styles.emptyState}>
                <div className={styles.emptySheet} aria-hidden="true"><FileText size={34} strokeWidth={1.2} /></div>
                <h3>A complete story, grounded in data.</h3>
                <p>Your verified SVG will appear here, ready to download and share.</p>
                <div className={styles.process}><span>Source</span><ArrowRight size={12} /><span>Validate</span><ArrowRight size={12} /><span>Compose</span><ArrowRight size={12} /><span>Verify</span></div>
              </div>
            )}

            {result && (reportLinks.length > 0 || Boolean(result.summary) || Boolean(result.checks)) && (
              <div className={styles.artifacts}>
                <h3>{completed ? "Evidence & handoff" : "Run diagnostics"}</h3>
                <div className={styles.artifactLinks}>{reportLinks.map(([key, url]) => <a key={key} href={url} download><FileJson size={15} />{ARTIFACT_LABELS[key] ?? key.replaceAll("_", " ")}<ArrowDownToLine size={13} /></a>)}</div>
                {(Boolean(result.summary) || Boolean(result.checks)) && <details className={styles.runDetails}><summary>View run details</summary><pre>{JSON.stringify({ ...result.summary, ...(result.checks ? { checks: result.checks } : {}) }, null, 2)}</pre></details>}
                {result.run_id && <p className={styles.runId}>Run {result.run_id}</p>}
              </div>
            )}
          </section>
        </div>
        <footer className={styles.footer}>RiskScribe <span>·</span> Source-backed communication, with a traceable result.</footer>
      </main>
    </div>
  );
}
