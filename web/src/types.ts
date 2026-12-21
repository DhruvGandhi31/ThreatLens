// Shapes returned by the review API (api/app.py). Every string in them may hold feed or model
// text, so it is only ever rendered as text.

export type Category =
  | "malware_distribution"
  | "command_and_control"
  | "malware_sample"
  | "suspected_phishing"
  | "insufficient_evidence";
export type Confidence = "low" | "medium" | "high";
export type Status = "pending" | "approved" | "rejected";
export type Verdict = "approved" | "rejected";

export interface FindingSummary {
  job_id: string;
  finding_id: string;
  indicator: string;
  category: Category;
  confidence: Confidence;
  drafted_by: string;
  fallback_reason: string | null;
  status: Status;
}

export interface Finding {
  finding_id: string;
  job_id: string;
  indicator: string;
  category: Category;
  confidence: Confidence;
  observed_facts: string[];
  inferences: string[];
  evidence_ids: string[];
  limitations: string[];
  review_status: "pending";
  drafted_by: string;
  fallback_reason: string | null;
}

export interface Evidence {
  evidence_id: string;
  indicator_id: string;
  indicator_type: string;
  indicator_value: string;
  host: string | null;
  port: number | null;
  source: string;
  source_record_id: string;
  content_hash: string;
  raw_value: string;
  observed_at: string;
  retrieved_at: string;
  snapshot_key: string;
  synthetic: boolean;
  threat_type: string | null;
  malware: string | null;
  status: string | null;
  confidence: number | null;
  reporter: string | null;
  tags: string[];
}

export interface Decision {
  job_id: string;
  finding_id: string;
  verdict: Verdict;
  decided_at: string;
  note: string;
}

export interface FindingDetail {
  finding: Finding;
  status: Status;
  decision: Decision | null;
  evidence: Evidence[];
  unresolved_evidence_ids: string[];
}
