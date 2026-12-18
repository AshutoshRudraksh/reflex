/**
 * ReflexClient: a typed fetch client for the Reflex HTTP API (design doc S5).
 * Types come from ./reflex.ts, which mirrors the Python pydantic contracts.
 */

import type { DecisionRecord, Outcome } from "./reflex";

export interface EvaluateOptions {
  tenant?: string;
  idempotencyKey?: string;
}

export interface Metrics {
  spec_id: string;
  decisions: number;
  accepted: number;
  coverage: number;
  outcomes_attached: number;
}

export interface FitPolicyRequest {
  spec_id: string;
  policy_id: string;
  version: string;
  payload: Record<string, unknown>;
}

export interface FitPolicyResponse {
  policy_id: string;
  version: string;
  spec_id: string;
  hash: string;
}

export class ReflexClient {
  private readonly baseUrl: string;

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  private async request<T>(
    path: string,
    init?: RequestInit,
  ): Promise<T> {
    const res = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    });
    if (!res.ok) {
      throw new Error(`Reflex API ${res.status}: ${await res.text()}`);
    }
    return (await res.json()) as T;
  }

  evaluate(
    specId: string,
    state: Record<string, unknown>,
    idempotencyKey?: string,
  ): Promise<DecisionRecord>;
  evaluate(
    specId: string,
    state: Record<string, unknown>,
    options?: EvaluateOptions,
  ): Promise<DecisionRecord>;
  async evaluate(
    specId: string,
    state: Record<string, unknown>,
    keyOrOptions?: string | EvaluateOptions,
  ): Promise<DecisionRecord> {
    const options: EvaluateOptions =
      typeof keyOrOptions === "string"
        ? { idempotencyKey: keyOrOptions }
        : (keyOrOptions ?? {});
    const body: Record<string, unknown> = { state };
    if (options.tenant !== undefined) body.tenant = options.tenant;
    if (options.idempotencyKey !== undefined) {
      body.idempotency_key = options.idempotencyKey;
    }
    return this.request<DecisionRecord>(
      `/v1/decisions/${encodeURIComponent(specId)}:evaluate`,
      { method: "POST", body: JSON.stringify(body) },
    );
  }

  async postOutcome(outcome: Outcome): Promise<Outcome> {
    return this.request<Outcome>(`/v1/outcomes`, {
      method: "POST",
      body: JSON.stringify(outcome),
    });
  }

  async fitPolicy(req: FitPolicyRequest): Promise<FitPolicyResponse> {
    return this.request<FitPolicyResponse>(`/v1/policies:fit`, {
      method: "POST",
      body: JSON.stringify(req),
    });
  }

  async metrics(specId: string): Promise<Metrics> {
    return this.request<Metrics>(
      `/v1/metrics/${encodeURIComponent(specId)}`,
      { method: "GET" },
    );
  }

  async replay(
    specId: string,
    states: Record<string, unknown>[],
  ): Promise<DecisionRecord[]> {
    return this.request<DecisionRecord[]>(`/v1/replays`, {
      method: "POST",
      body: JSON.stringify({ spec_id: specId, states }),
    });
  }
}
