import { readFile, realpath } from "node:fs/promises";
import path from "node:path";

const ROOT = path.join(process.cwd(), "public/renders");

export async function GET(_req: Request, ctx: { params: Promise<{ slug: string[] }> }) {
  const { slug } = await ctx.params;
  if (!slug.length || slug.some((part) => !part || part === "." || part === ".." || /[\\/\x00-\x1f]/.test(part))) {
    return new Response("not found", { status: 404 });
  }
  try {
    const root = await realpath(ROOT);
    const file = await realpath(path.resolve(root, ...slug));
    if (!file.startsWith(root + path.sep)) return new Response("not found", { status: 404 });
    const body = await readFile(file);
    const type = file.endsWith(".svg") ? "image/svg+xml" : file.endsWith(".png") ? "image/png" : file.endsWith(".json") ? "application/json" : "application/octet-stream";
    return new Response(body, { headers: {
      "content-type": type,
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "content-security-policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox",
    } });
  } catch {
    return new Response("not found", { status: 404 });
  }
}
