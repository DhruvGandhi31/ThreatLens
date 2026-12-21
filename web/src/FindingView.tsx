import { useState } from "react";
import { utc, words } from "./format";
import type { Evidence, FindingDetail, Verdict } from "./types";

// Everything from a feed, the model or a reviewer is rendered as React text, which escapes it.
// Nothing here builds a link, an image or HTML from that text.

function Statements({ title, items }: { title: string; items: string[] }) {
  return (
    <section>
      <h3>{title}</h3>
      {items.length === 0 ? (
        <p className="muted">None.</p>
      ) : (
        <ul>
          {items.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Field({ label, value }: { label: string; value: string | number | null }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value === null || value === "" ? <span className="muted">none</span> : value}</dd>
    </>
  );
}

function EvidenceRecord({ item }: { item: Evidence }) {
  return (
    <article className="record">
      <h4>
        <code>{item.evidence_id}</code>
      </h4>
      <dl>
        <Field label="Source" value={`${item.source} record ${item.source_record_id}`} />
        <Field label="Indicator" value={`${item.indicator_type} ${item.indicator_value}`} />
        <Field label="Port" value={item.port} />
        <Field label="Threat type" value={item.threat_type} />
        <Field label="Malware" value={item.malware} />
        <Field label="Status when retrieved" value={item.status} />
        <Field label="Feed confidence" value={item.confidence} />
        <Field label="Tags" value={item.tags.join(", ")} />
        <Field label="Reporter" value={item.reporter} />
        <Field label="Listed (feed time)" value={utc(item.observed_at)} />
        <Field label="Retrieved" value={utc(item.retrieved_at)} />
        <Field label="Snapshot" value={item.snapshot_key} />
        <Field label="Content SHA-256" value={item.content_hash} />
        <Field label="Synthetic" value={item.synthetic ? "yes" : "no"} />
      </dl>
    </article>
  );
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
      <section className={`decision ${decision.verdict}`}>
        <h3>{decision.verdict === "approved" ? "Approved" : "Rejected"}</h3>
        <p>{utc(decision.decided_at)}</p>
        {decision.note && <p>Note: {decision.note}</p>}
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
    <section className="decision">
      <h3>Decision</h3>
      <label>
        Note (optional)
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
      {unresolved && <p className="warning">Approval needs every cited record to resolve.</p>}
      <p className="muted">A decision is final: it cannot be changed afterwards.</p>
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
    <div className="finding">
      <div className="claims">
        <h2>
          <code>{finding.indicator}</code>
        </h2>
        <p className="meta">
          {words(finding.category)} · {finding.confidence} confidence · drafted by{" "}
          {finding.drafted_by}
          {finding.fallback_reason && ` (template used: ${words(finding.fallback_reason)})`}
        </p>
        <Statements title="Observed facts" items={finding.observed_facts} />
        <Statements title="Inferences" items={finding.inferences} />
        <Statements title="Limitations" items={finding.limitations} />
        <DecisionPanel key={finding.finding_id} detail={detail} onDecide={onDecide} />
      </div>
      <div className="evidence">
        <h3>Cited evidence ({finding.evidence_ids.length})</h3>
        {detail.unresolved_evidence_ids.length > 0 && (
          <div className="warning">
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
      </div>
    </div>
  );
}
