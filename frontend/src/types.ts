export type IncidentStatus =
  | "open"
  | "investigating"
  | "mitigated"
  | "resolved"
  | "closed";

export type Severity = "low" | "medium" | "high" | "critical";

export type Incident = {
  id: string;
  incident_id: string;
  service_name: string;
  description: string;
  error_code: string | null;
  severity: Severity;
  logs: string | null;
  recent_deployment: boolean;
  deployment_id: string | null;
  deployment_context: string | null;
  status: IncidentStatus;
  created_at: string;
  resolved_at: string | null;
  actual_root_cause: string | null;
};

export type HistoricalFix = {
  source_id: string;
  description: string;
  outcome: string | null;
};

export type DisplayedMemory = {
  memory_id: string;
  text: string;
  source_reference: string;
};

export type EvidenceSource = {
  source_id: string;
  title: string;
  reference: string;
  excerpt: string | null;
  relevance_reason: string;
};

export type HistoricalEvidence = {
  source_id: string;
  source_uri: string;
  title: string;
  text: string;
  service_name: string | null;
  error_signature: string | null;
  record_type: string | null;
  successful_fixes: HistoricalFix[];
  failed_fixes: HistoricalFix[];
};

export type InvestigationResult = {
  investigation_id: string | null;
  incident_id: string;
  provider: string;
  provider_label: string;
  incident: Record<string, unknown>;
  root_cause: string;
  summary: string;
  matching_services: string[];
  matching_error_signatures: string[];
  historical_incidents: HistoricalEvidence[];
  successful_fixes: HistoricalFix[];
  failed_fixes: HistoricalFix[];
  missing_information: string[];
  source_references: EvidenceSource[];
  accepted_memories: DisplayedMemory[];
  rejected_memories: Array<{ memory_id: string; accepted: boolean; reason: string }>;
  hindsight_status: string;
  hindsight_error: string | null;
  confidence?: number | null;
};

export type EvidenceReference = {
  id: string;
  evidence_type: string;
  reference_uri: string | null;
  title: string;
  excerpt: string | null;
  relevance_reason: string | null;
  created_at: string;
};

export type FixAttempt = {
  id: string;
  attempt_number: number;
  proposed_fix: string;
  status: "succeeded" | "failed" | "inconclusive";
  outcome: string;
  performed_by: string;
  attempted_at: string;
};

export type EngineerFeedback = {
  id: string;
  feedback_type: string;
  confirmed_root_cause: string | null;
  comments: string;
  confirmed_by: string;
  created_at: string;
};

export type InvestigationRecord = {
  id: string;
  status: string;
  ai_summary: string | null;
  ai_hypotheses: string[];
  created_at: string;
  evidence_references: EvidenceReference[];
  fix_attempts: FixAttempt[];
  feedback: EngineerFeedback[];
};

export type TimelineEvent = {
  id: string;
  event_type: string;
  actor_type: string;
  actor: string;
  message: string;
  event_data: Record<string, unknown>;
  created_at: string;
};

export type HistoryRecord = {
  incident: Incident;
  investigations: InvestigationRecord[];
  timeline: TimelineEvent[];
};

export type RetentionResult = {
  status: string;
  error: string | null;
  result: Record<string, unknown> | null;
};

export type IncidentDetails = {
  incident: Incident;
  investigations: InvestigationRecord[];
};

export type Page = "dashboard" | "new-incident" | "history" | "learning";

export const LEARNING_INCIDENT_IDS = [
  "SYNTH-INC-001",
  "SYNTH-INC-005",
  "SYNTH-INC-020",
] as const;
