import { handleRun } from "../../../lib/arxiv-run.ts";

export const runtime = "nodejs";
export const maxDuration = 1200;

export async function POST(request: Request) {
  return handleRun(request);
}
