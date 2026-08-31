import { execFile } from "child_process";
import path from "path";
import { promisify } from "util";
import { NextResponse } from "next/server";

export const runtime = "nodejs";

const execFileAsync = promisify(execFile);

interface RunBody {
  request?: string;
  selected_chart_subtype?: string;
  selected_framework_id?: string;
  selected_variant_id?: string;
}

export async function POST(req: Request) {
  const body = (await req.json()) as RunBody;
  const { request, selected_chart_subtype, selected_framework_id, selected_variant_id } = body ?? {};
  if (!request || typeof request !== "string" || !request.trim()) {
    return NextResponse.json({ error: "request is required" }, { status: 400 });
  }
  for (const override of [selected_chart_subtype, selected_framework_id, selected_variant_id]) {
    if (override !== undefined && typeof override !== "string") {
      return NextResponse.json({ error: "overrides must be strings" }, { status: 400 });
    }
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

  try {
    const { stdout } = await execFileAsync(pythonPath, args, { maxBuffer: 50e6 });
    return NextResponse.json(JSON.parse(stdout));
  } catch (e) {
    const err = e as { code?: unknown; stderr?: string; message?: string };
    if (typeof err.code === "number") {
      return NextResponse.json({ error: err.stderr?.trim() || err.message }, { status: 400 });
    }
    return NextResponse.json({ error: err.message ?? "pipeline failed" }, { status: 500 });
  }
}
