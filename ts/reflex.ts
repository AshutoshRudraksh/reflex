/**
 * Reflex contracts, mirrored in TypeScript.
 * The Python pydantic models in reflex/core are the source of truth;
 * these types track schemas/*.schema.json (semver-locked to the spec).
 */

export type DecisionType = "choice" | "score" | "boolean";
export type Mode = "shadow" | "active";
export type Fallback = "defer" | "fail_open" | "fail_closed";
export type ConsequenceClass = "low" | "medium" | "high";
export type Action = "allow" | "ask" | "block";

export interface DecisionSpec {
  id: string;
  version: string;
  type: DecisionType;
  options?: string[] | null;
  range?: [number, number] | null;
  state_schema: string;
  risk_target: number;
  mode: Mode;
  fallback: Fallback;
  tiers: string[];
  consequence_class: ConsequenceClass;
  min_support: number;
  field_permissions: Record<string, string[]>;
}

export interface BackendResult {
  backend_name: string;
  backend_version: string;
  answer?: unknown;
  score?: number | null;
  abstained: boolean;
  abstain_reason?: string | null;
  latency_ms: number;
  cost_estimate: number;
  metadata: Record<string, unknown>;
}

export interface TierAttempt {
  attempt_id: string;
  tier: string;
  backend_name: string;
  backend_version: string;
  answer?: unknown;
  score?: number | null;
  abstained: boolean;
  abstain_reason?: string | null;
  invalid: boolean;
  invalid_reason?: string | null;
  hard: boolean;
  rejected: boolean;
  latency_ms: number;
  cost_estimate: number;
}

export interface DecisionRecord {
  decision_id: string;
  tenant: string;
  timestamp: string;
  spec_id: string;
  spec_version: string;
  spec_hash: string;
  policy_id?: string | null;
  policy_version?: string | null;
  policy_hash?: string | null;
  state_hash: string;
  feature_manifest: string[];
  attempts: TierAttempt[];
  answer?: unknown;
  accepted: boolean;
  action?: Action | null;
  risk_estimate?: number | null;
  abstain_reason?: string | null;
  mode: Mode;
  total_latency_ms: number;
  total_cost: number;
}

export interface Outcome {
  outcome_id: string;
  decision_id: string;
  label: unknown;
  utility?: number | null;
  source: string;
  observed_at: string;
}
