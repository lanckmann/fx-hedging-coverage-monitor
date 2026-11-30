export type CoverageLine = {
  currency: string;
  bucket: string;
  exposure: string;
  hedged: string;
  open: string;
  ratio: string | null;
  min_ratio: string | null;
  max_ratio: string | null;
  status: string;
  open_in_base: string | null;
};

export type Coverage = {
  as_of: string;
  base_currency: string;
  rates_as_of: string | null;
  lines: CoverageLine[];
  alerts: CoverageLine[];
  matured_excluded: number;
};

export type Exposure = {
  id: string;
  reference: string;
  entity: string;
  currency: string;
  amount: string;
  value_date: string;
};

export type Hedge = {
  id: string;
  currency: string;
  notional: string;
  forward_rate: string;
  maturity_date: string;
  counterparty: string;
  status: string;
};

export type AuditEvent = {
  seq: number;
  type: string;
  actor: string;
  recorded_at: string;
  hash: string;
  summary: string;
};

export type FieldProblem = { line?: number; field: string; message: string };

export class ApiError extends Error {
  constructor(
    message: string,
    public details: unknown,
  ) {
    super(message);
  }

  problems(): FieldProblem[] {
    return Array.isArray(this.details) ? (this.details as FieldProblem[]) : [];
  }
}

let actor = "analyste";
export const setActor = (name: string) => {
  actor = name.trim() || "analyste";
};

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Actor", actor);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...init, headers });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(body?.message ?? `Erreur ${response.status}`, body?.details ?? null);
  }
  return body as T;
}

export const api = {
  coverage: (asOf: string) => call<Coverage>(`/api/coverage?as_of=${asOf}`),
  exposures: () => call<Exposure[]>("/api/exposures"),
  hedges: () => call<Hedge[]>("/api/hedges"),
  audit: () => call<AuditEvent[]>("/api/audit?limit=200"),
  verify: () =>
    call<{ ok: boolean; count: number; first_bad_seq?: number; reason?: string }>(
      "/api/audit/verify",
    ),
  replay: () =>
    call<{ ok: boolean; events_replayed: number }>("/api/audit/replay", { method: "POST" }),
  importExposures: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return call<{ rows_imported: number }>("/api/exposures/import", { method: "POST", body: form });
  },
  bookHedge: (hedge: Omit<Hedge, "id" | "status">) =>
    call<{ id: string }>("/api/hedges", { method: "POST", body: JSON.stringify(hedge) }),
  cancelHedge: (id: string, reason: string) =>
    call<{ id: string }>(`/api/hedges/${id}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  refreshRates: (source: "bce" | "exemple") =>
    call<{ as_of: string; count: number }>(`/api/rates/refresh?source=${source}`, {
      method: "POST",
    }),
};
