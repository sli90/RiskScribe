import { execFile } from "child_process";
import path from "path";
import { promisify } from "util";
import { NextResponse } from "next/server";
import { BASE_PATH } from "@/lib/utils";

export const runtime = "nodejs";

const execFileAsync = promisify(execFile);

const RENDER_ID_RE = /^run-\d{10,16}-[a-z0-9]{4,8}$/;

interface RunBody {
  request?: string;
  selected_chart_subtype?: string;
  selected_framework_id?: string;
  selected_variant_id?: string;
  render?: boolean;
  render_id?: string;
}

export async function POST(req: Request) {
  const body = (await req.json()) as RunBody;
  const { request, selected_chart_subtype, selected_framework_id, selected_variant_id, render_id } = body ?? {};
  if (!request || typeof request !== "string" || !request.trim()) {
    return NextResponse.json({ error: "request is required" }, { status: 400 });
  }
  for (const override of [selected_chart_subtype, selected_framework_id, selected_variant_id]) {
    if (override !== undefined && typeof override !== "string") {
      return NextResponse.json({ error: "overrides must be strings" }, { status: 400 });
    }
  }
  if (render_id !== undefined && typeof render_id !== "string") {
    return NextResponse.json({ error: "render_id must be a string" }, { status: 400 });
  }

  const pythonPath =
    process.env.PIPELINE_PYTHON ?? path.join(process.cwd(), "../riskscribe_supplement/.venv/bin/python");
  const scriptPath = path.join(process.cwd(), "../backend/pipeline_runner.py");

  // --retrieve enables live PostGIS lookups (docker compose up in riskscribe_supplement);
  // if the DB is down the pipeline degrades gracefully, same as before.
  const args = [scriptPath, request, "--retrieve"];
  if (selected_chart_subtype) args.push("--chart", selected_chart_subtype);
  if (selected_framework_id) args.push("--framework", selected_framework_id);
  if (selected_variant_id) {
    // UI id is "<frameworkId>-<variantIdWithinFramework>" — the runner only wants the variant part.
    args.push("--variant", selected_variant_id.split("-").pop()!);
  }
  let renderUrl: string | null = null;
  let renderDir: string | null = null;
  if (body.render === true) {
    const id = render_id && RENDER_ID_RE.test(render_id) ? render_id : `run-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    renderDir = path.join(process.cwd(), "public/renders", id);
    args.push("--render", renderDir);
    renderUrl = `${BASE_PATH}/api/renders/${id}/infographic.svg`;
  }

  try {
    const { stdout } = await execFileAsync(pythonPath, args, { maxBuffer: 50e6 });
    const doc = JSON.parse(stdout);
    if (renderUrl && renderDir && doc.render) {
      doc.render.url = renderUrl;
      if (process.env.RISKSCRIBE_DECORATE === "1") {
        try {
          const decorateScript = path.join(process.cwd(), "../backend/decorate_infographic.py");
          await execFileAsync(pythonPath, [decorateScript, renderDir], { timeout: 8 * 60_000 });
          doc.render.decorated_url = renderUrl.replace(/infographic\.svg$/, "decorated.png");
        } catch (decorateErr) {
          console.error("decoration failed:", decorateErr);
        }
      }
    }
    return NextResponse.json(doc);
  } catch (e) {
    const err = e as { code?: unknown; stderr?: string; message?: string };
    if (typeof err.code === "number") {
      return NextResponse.json({ error: err.stderr?.trim() || err.message }, { status: 400 });
    }
    return NextResponse.json({ error: err.message ?? "pipeline failed" }, { status: 500 });
  }
}
