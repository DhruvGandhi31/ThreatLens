import { useState } from "react";
import { sentence, utc, words } from "./format";
import type { Evidence, Finding, FindingDetail, Verdict } from "./types";

// Everything from a feed, the model or a reviewer is rendered as React text, which escapes it.
// Nothing here builds a link, an image or HTML from that text.

// Each kind of statement is set differently, so a reviewer sees what is recorded and what is guessed.
type StatementKind = "fact" | "inference" | "limitation";

function Statements(props: { kind: StatementKind; title: string; hint: string; items: string[] }) {
  return (
    <section className={`statements ${props.kind}`}>
      <div className="statements-head">
        <h3>{props.title}</h3>
        <p className="statements-hint">{props.hint}</p>
      </div>
      {props.items.length === 0 ? (
        <p className="statements-none">None.</p>
      ) : (
        <ul>
          {props.items.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Field(props: { label: string; value: string | number | null; mono?: boolean }) {
  const empty = props.value === null || props.value === "";
  return (
    <>
      <dt>{props.label}</dt>
      <dd className={props.mono && !empty ? "mono" : undefined}>
        {empty ? <span className="none">none</span> : props.value}
      </dd>
    </>
  );
}

const SOURCE_NAME: Record<string, string> = { urlhaus: "URLhaus", threatfox: "ThreatFox" };

function EvidenceRecord({ item }: { item: Evidence }) {
  return (
    <article className="record">
      <header className="record-head">
        <code className="record-id">{item.evidence_id}</code>
        <span className="record-source">
          {SOURCE_NAME[item.source] ?? item.source} record {item.source_record_id}
        </span>
      </header>
      <dl className="record-fields">
        <Field label={`Indicator (${item.indicator_type})`} value={item.indicator_value} mono />
        <Field label="Port" value={item.port} />
        <Field label="Threat type" value={item.threat_type} />
        <Field label="Malware" value={item.malware} />
        <Field label="Status at retrieval" value={item.status} />
        <Field label="Feed confidence" value={item.confidence} />
        <Field label="Tags" value={item.tags.join(", ")} />
        <Field label="Reporter" value={item.reporter} />
      </dl>
      <dl className="record-fields record-provenance">
        <Field label="Listed (feed time)" value={utc(item.observed_at)} />
        <Field label="Retrieved" value={utc(item.retrieved_at)} />
        <Field label="Snapshot" value={item.snapshot_key} mono />
        <Field label="Content SHA-256" value={item.content_hash} mono />
        <Field label="Synthetic" value={item.synthetic ? "yes" : "no"} />
      </dl>
    </article>
  );
}

function drafter(finding: Finding): string {
  if (finding.drafted_by !== "baseline") return "Drafted by the model.";
  if (!finding.fallback_reason) return "Drafted by the template.";
  return `Drafted by the template instead of the model (reason: ${words(finding.fallback_reason)}).`;
}

interface DecisionPanelProps {
  detail: FindingDetail;
  onDecide: (verdict: Verdict, note: string) => Promise<void>;
}

function DecisionPanel({ detail, onDecide }: DecisionPanelProps) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const { decision } = detail;
  if (decision) {
    return (
      <section className={`decision decided ${decision.verdict}`} aria-label="Decision">
        <p className="verdict">
          {decision.verdict === "approved" ? "Approved" : "Rejected"} on{" "}
          {utc(decision.decided_at)}
        </p>
        {decision.note && <p className="verdict-note">Note: {decision.note}</p>}
      </section>
    );
  }
  const unresolved = detail.unresolved_evidence_ids.length > 0;
  const submit = async (verdict: Verdict) => {
    setBusy(true);
    try {
      await onDecide(verdict, note);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="decision" aria-label="Decision">
      <label className="decision-note">
        Note for the record (optional)
        <input
          type="text"
          maxLength={500}
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      <div className="buttons">
        <button
          type="button"
          className="approve"
          disabled={busy || unresolved}
          onClick={() => void submit("approved")}
        >
          Approve
        </button>
        <button
          type="button"
          className="reject"
          disabled={busy}
          onClick={() => void submit("rejected")}
        >
          Reject
        </button>
      </div>
      <p className="decision-help">
        {unresolved && (
          <span className="decision-blocked">Approval needs every cited record to resolve. </span>
        )}
        A decision is final and can't be changed.
      </p>
    </section>
  );
}

export interface FindingViewProps {
  detail: FindingDetail;
  onDecide: (verdict: Verdict, note: string) => Promise<void>;
}

export function FindingView({ detail, onDecide }: FindingViewProps) {
  const { finding } = detail;
  return (
    <article className="finding">
      <div className="finding-body">
        <div className="claims">
          <header className="claims-head">
            <h2 className="finding-indicator">{finding.indicator}</h2>
            <p className="finding-meta">
              {sentence(finding.category)}, {finding.confidence} confidence. {drafter(finding)}
            </p>
          </header>
          <Statements
            kind="fact"
            title="Observed facts"
            hint="What the cited records say"
            items={finding.observed_facts}
          />
          <Statements
            kind="inference"
            title="Inferences"
            hint="The drafter's reading, not checked"
            items={finding.inferences}
          />
          <Statements
            kind="limitation"
            title="Limitations"
            hint="What the records can't show"
            items={finding.limitations}
          />
        </div>
        <section className="records" aria-label="Cited records">
          <h3>Cited records ({finding.evidence_ids.length})</h3>
          {detail.unresolved_evidence_ids.length > 0 && (
            <div className="unresolved">
              Not found in the evidence index:
              <ul>
                {detail.unresolved_evidence_ids.map((id) => (
                  <li key={id}>
                    <code>{id}</code>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {detail.evidence.map((item) => (
            <EvidenceRecord key={item.evidence_id} item={item} />
          ))}
        </section>
      </div>
      <DecisionPanel key={finding.finding_id} detail={detail} onDecide={onDecide} />
    </article>
  );
}
