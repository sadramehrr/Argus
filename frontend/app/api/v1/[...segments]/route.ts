const hosts = new Set(["127.0.0.1:3000", "localhost:3000"]);
const origins = new Set(["http://127.0.0.1:3000", "http://localhost:3000"]);
const maxBody = 32_768;

function error(detail: string, status: number) {
  return Response.json({ detail }, { status });
}

async function proxy(request: Request) {
  if (process.env.MARKETHUB_INTERNAL_API !== "1") return error("Not found", 404);
  if (!hosts.has(request.headers.get("host") ?? "")) return error("Local access required", 403);

  const origin = request.headers.get("origin");
  const headers = new Headers();
  if (origin && !origins.has(origin)) return error("Origin not allowed", 403);
  if (origin) headers.set("Origin", origin);

  let body: string | undefined;
  if (request.method === "POST" || request.method === "PATCH") {
    const mediaType = request.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
    if (mediaType !== "application/json") return error("Expected JSON", 415);
    if (Number(request.headers.get("content-length")) > maxBody) return error("Request too large", 413);
    body = await request.text();
    if (new TextEncoder().encode(body).length > maxBody) return error("Request too large", 413);
    headers.set("Content-Type", "application/json");
  }

  const { pathname, search } = new URL(request.url);
  try {
    const upstream = await fetch("http://127.0.0.1:8000" + pathname + search, {
      method: request.method, headers, body, cache: "no-store",
      redirect: "manual", signal: AbortSignal.timeout(17_000),
    });
    const forwarded = new Headers({ "Cache-Control": "no-store" });
    for (const name of ["Content-Type", "Retry-After"]) {
      const value = upstream.headers.get(name);
      if (value) forwarded.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers: forwarded });
  } catch {
    return error("The local API is temporarily unavailable", 503);
  }
}

export { proxy as GET, proxy as POST, proxy as DELETE, proxy as PATCH };
