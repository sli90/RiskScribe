import { readFile } from "fs/promises";
import path from "path";

const ROOT = path.join(process.cwd(), "public/renders");

export async function GET(_req: Request, ctx: { params: Promise<{ slug: string[] }> }) {
  const { slug } = await ctx.params;
  const file = path.resolve(ROOT, ...slug);
  if (!file.startsWith(ROOT + path.sep)) return new Response("not found", { status: 404 });
  try {
    const body = await readFile(file);
    const type = file.endsWith(".svg")
      ? "image/svg+xml"
      : file.endsWith(".png")
        ? "image/png"
        : file.endsWith(".json")
          ? "application/json"
          : "application/octet-stream";
    return new Response(body, { headers: { "content-type": type, "cache-control": "public, max-age=31536000, immutable" } });
  } catch {
    return new Response("not found", { status: 404 });
  }
}
