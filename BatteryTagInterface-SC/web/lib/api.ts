const base = process.env.NEXT_PUBLIC_API_BASE ?? "";

export class ApiRequestError extends Error {
  constructor(message: string, public status: number, public code?: string) {
    super(message);
    this.name = "ApiRequestError";
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${base}${path}`, { cache: "no-store", ...init });
  const body = await response.json();
  if (!response.ok) throw new ApiRequestError(body.error || `Request failed (${response.status})`, response.status, body.code);
  return body as T;
}

export function getJson<T>(path: string): Promise<T> {
  return request<T>(path);
}

export function postJson<T>(path: string, data: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}
