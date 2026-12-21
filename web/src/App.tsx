import { useCallback, useEffect, useState } from "react";
import { ApiError, decide, getFinding, listFindings } from "./api";
import { words } from "./format";
import { FindingView } from "./FindingView";
import type { FindingDetail, FindingSummary, Verdict } from "./types";

interface Selected {
  jobId: string;
  findingId: string;
}

function message(error: unknown): string {
  if (error instanceof ApiError) return `The API answered ${error.status}: ${words(error.detail)}.`;
  return "The review API could not be reached. Is python -m api running?";
}

function FindingList(props: {
  findings: FindingSummary[];
  selected: Selected | null;
  onSelect: (selected: Selected) => void;
}) {
  return (
    <nav className="list" aria-label="Findings">
      {props.findings.map((f) => (
        <button
          key={`${f.job_id}/${f.finding_id}`}
          type="button"
          className={f.finding_id === props.selected?.findingId ? "item current" : "item"}
          onClick={() => props.onSelect({ jobId: f.job_id, findingId: f.finding_id })}
        >
          <span className="indicator">{f.indicator}</span>
          <span className="tags">
            <span className={`status ${f.status}`}>{f.status}</span> {words(f.category)} ·{" "}
            {f.confidence} · {f.drafted_by}
          </span>
        </button>
      ))}
    </nav>
  );
}

export function App() {
  const [findings, setFindings] = useState<FindingSummary[]>([]);
  const [selected, setSelected] = useState<Selected | null>(null);
  const [detail, setDetail] = useState<FindingDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setFindings(await listFindings());
    } catch (caught) {
      setError(message(caught));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!selected) return;
    let current = true;
    setDetail(null);
    getFinding(selected.jobId, selected.findingId)
      .then((loaded) => current && setDetail(loaded))
      .catch((caught: unknown) => current && setError(message(caught)));
    return () => {
      current = false;
    };
  }, [selected]);

  const onDecide = async (verdict: Verdict, note: string) => {
    if (!selected) return;
    setError(null);
    try {
      await decide(selected.jobId, selected.findingId, verdict, note);
      setDetail(await getFinding(selected.jobId, selected.findingId));
      await refresh();
    } catch (caught) {
      setError(message(caught));
    }
  };

  const pending = findings.filter((f) => f.status === "pending").length;
  return (
    <div className="app">
      <header>
        <h1>ThreatLens review</h1>
        <p>
          {findings.length} findings, {pending} pending. A feed listing is not proof that a host,
          file or person is malicious.
        </p>
        <p className="exports">
          Export approved findings: <a href="/api/export.json">JSON</a> ·{" "}
          <a href="/api/export.md">Markdown</a>
        </p>
      </header>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      <main>
        <FindingList findings={findings} selected={selected} onSelect={setSelected} />
        {detail ? (
          <FindingView detail={detail} onDecide={onDecide} />
        ) : (
          <p className="muted placeholder">
            {selected ? "Loading…" : "Choose a finding to review it next to its evidence."}
          </p>
        )}
      </main>
    </div>
  );
}
