import type { Decision, FindingDetail, FindingSummary, Verdict } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(`${status} ${detail}`);
  }
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // keep the status text
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

function findingPath(jobId: string, findingId: string): string {
  return `/api/findings/${encodeURIComponent(jobId)}/${encodeURIComponent(findingId)}`;
}

export async function listFindings(): Promise<FindingSummary[]> {
  return readJson(await fetch("/api/findings"));
}

export async function getFinding(jobId: string, findingId: string): Promise<FindingDetail> {
  return readJson(await fetch(findingPath(jobId, findingId)));
}

export async function decide(
  jobId: string,
  findingId: string,
  verdict: Verdict,
  note: string,
): Promise<Decision> {
  const response = await fetch(`${findingPath(jobId, findingId)}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ verdict, note }),
  });
  return readJson(response);
}
