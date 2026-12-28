import { proxyToApi } from "@/lib/api/proxy";

/** Repassa /api/v1/* para a API. Detalhes e limites em src/lib/api/proxy.ts. */
async function handle(request: Request, ctx: RouteContext<"/api/[...path]">): Promise<Response> {
  const { path } = await ctx.params;
  return proxyToApi(request, path, { apiUrl: process.env.HB_API_URL });
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle; // correções da revisão (PATCH /v1/observations, /v1/exams)
export const DELETE = handle;
