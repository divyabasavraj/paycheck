// The PayCheck API (FastAPI, src/paycheck/dashboard.py). This app is only a view of it.

export const API = (process.env.NEXT_PUBLIC_PAYCHECK_API ?? "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, token?: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, {
      ...init,
      headers: {
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, `Can't reach the PayCheck server at ${API}. Is it running?`);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body.detail ?? `The server answered ${res.status}.`);
  }
  return res.json();
}

// Money comes as a decimal string, never a float.
export type Money = string;

export type Finding = {
  kind: string;
  category: "rule_violation" | "rule_change";
  amount: Money | null;
  detail: string;
  rule: string;
};

export type Clock = { label: string; due: string; days_left: number; approximate: boolean };

export type Complaint = {
  step: string;
  ladder: [string, string][];
  filed_on: string | null;
  clocks: Clock[];
  text: string;
};

export type AuditView = {
  id: number;
  platform: string;
  subject: string;
  issued_on: string | null;
  owed: Money;
  lost: Money;
  findings: Finding[];
  notes: string[];
  complaint: Complaint | null;
};

export type WorkerPage = {
  language: "en" | "hi" | "bn" | "kn";
  language_name: string;
  owed: Money;
  lost: Money;
  audits: AuditView[];
  draft_waiting: boolean;
};

export type RateImpact = {
  platform: string;
  zone: string | null;
  since: string;
  changes: string[];
  riders: number;
  orders_before: number;
  orders_after: number;
  per_hour_before: Money;
  per_hour_after: Money;
  lost: Money;
  change_pct: Money;
};

export type Pattern = {
  platform: string;
  kind: string;
  zone: string | null;
  checks: number;
  hits: number;
  riders: number;
  owed: Money;
  rate_elsewhere: Money | null;
  since: string | null;
  rate: Money;
};

export type AreaStat = {
  name: string;
  lat: number;
  lon: number;
  riders: number | null;
  orders: number | null;
  per_hour: Money | null;
  patterns: number;
};

export type CollectiveView = {
  report: {
    riders: number;
    checks: number;
    first_day: string | null;
    last_day: string | null;
    impacts: RateImpact[];
    patterns: Pattern[];
    hidden: number;
  };
  areas: AreaStat[];
  brief: string;
  simulated: boolean;
};

export type Step = {
  id: number;
  at: string;
  run: number;
  rider: string;
  agent: string;
  text: string;
  data: Record<string, unknown>;
};

export type Screen = { name: string; kind: string; planted_issue: string };

export type Reply = { text: string; agent: string; language: string };
