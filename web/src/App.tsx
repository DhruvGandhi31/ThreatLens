import { useCallback, useEffect, useState } from "react";
import { ApiError, decide, getFinding, listFindings } from "./api";
import { sentence, STATUS_LABEL, words } from "./format";
import { FindingView } from "./FindingView";
import type { FindingDetail, FindingSummary, Verdict } from "./types";

interface Selected {
  jobId: string;
  findingId: string;
}

function message(error: unknown): string {
  if (error instanceof ApiError) {
    return `The review API answered ${error.status}: ${words(error.detail)}.`;
  }
  return "Can't reach the review API. Start it with: uv run python -m api";
}

function FindingList(props: {
  findings: FindingSummary[];
  selected: Selected | null;
  onSelect: (selected: Selected) => void;
}) {
  if (props.findings.length === 0) {
    return (
      <nav className="queue" aria-label="Findings">
        <p className="queue-empty">
          No findings to review. Draft some with: uv run python -m agent.run --day YYYY-MM-DD
        </p>
      </nav>
    );
  }
  return (
    <nav className="queue" aria-label="Findings">
      {props.findings.map((f) => {
        const current = f.finding_id === props.selected?.findingId;
        return (
          <button
            key={`${f.job_id}/${f.finding_id}`}
            type="button"
            className={`item ${f.status}`}
            aria-current={current ? "true" : undefined}
            onClick={() => props.onSelect({ jobId: f.job_id, findingId: f.finding_id })}
          >
            <span className="item-indicator">{f.indicator}</span>
            <span className="item-summary">
              <span className="item-status">{STATUS_LABEL[f.status]}</span>
              <span>
                {sentence(f.category)}, {f.confidence} confidence
              </span>
            </span>
          </button>
        );
      })}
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
      <header className="masthead">
        <div>
          <h1>ThreatLens review</h1>
          <p className="masthead-count">
            {findings.length} findings, {pending} waiting for review
          </p>
        </div>
        <p className="masthead-caution">
          A feed listing is not proof that a host, file or person is malicious.
        </p>
        <p className="masthead-downloads">
          Download approved findings: <a href="/api/export.md">Markdown</a>,{" "}
          <a href="/api/export.json">JSON</a>
        </p>
      </header>
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      <main className="desk">
        <FindingList findings={findings} selected={selected} onSelect={setSelected} />
        {detail ? (
          <FindingView detail={detail} onDecide={onDecide} />
        ) : (
          <p className="desk-placeholder">
            {selected
              ? "Loading the finding…"
              : "Choose a finding to check it against the records it cites."}
          </p>
        )}
      </main>
    </div>
  );
}
