import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FindingView } from "./FindingView";
import type { Evidence, FindingDetail } from "./types";

// Feed and model text can carry markup written to attack the reviewer. It must arrive as text.
const HOSTILE = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
const LINK = "[click](http://evil.example/login) http://evil.example/x";

const evidence: Evidence = {
  evidence_id: "ev_aaaaaaaaaaaaaaaaaaaaaaaa",
  indicator_id: "ind_aaaaaaaaaaaaaaaaaaaaaaaa",
  indicator_type: "url",
  indicator_value: "http://evil.example/<b>x</b>",
  host: "evil.example",
  port: null,
  source: "urlhaus",
  source_record_id: "9000001",
  content_hash: "0".repeat(64),
  raw_value: "http://evil.example/<b>x</b>",
  observed_at: "2026-12-19T08:15:02Z",
  retrieved_at: "2026-12-20T00:00:00Z",
  snapshot_key: "fixtures/urlhaus_recent_urls.synthetic.json",
  synthetic: true,
  threat_type: "malware_download",
  malware: HOSTILE,
  status: "online",
  confidence: null,
  reporter: HOSTILE,
  tags: [HOSTILE, LINK],
};

function detail(overrides: Partial<FindingDetail> = {}): FindingDetail {
  return {
    finding: {
      finding_id: "finding-aaaaaaaaaaaaaaaaaaaaaaaa",
      job_id: "job-20261220T000000Z-20261221T000000Z",
      indicator: "http://evil.example/<b>x</b>",
      category: "malware_distribution",
      confidence: "low",
      observed_facts: [HOSTILE, LINK],
      inferences: [HOSTILE],
      evidence_ids: [evidence.evidence_id],
      limitations: ["One source only."],
      review_status: "pending",
      drafted_by: "model",
      fallback_reason: null,
    },
    status: "pending",
    decision: null,
    evidence: [evidence],
    unresolved_evidence_ids: [],
    ...overrides,
  };
}

const render = (value: FindingDetail) =>
  renderToStaticMarkup(<FindingView detail={value} onDecide={async () => {}} />);

describe("FindingView", () => {
  it("renders feed and model text as text, never as markup or links", () => {
    const html = render(detail());
    expect(html).not.toMatch(/<(img|script|b|a)[\s>]/);
    expect(html).not.toContain("href");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
    expect(html).toContain("[click](http://evil.example/login)");
  });

  it("offers approve and reject while the finding is pending", () => {
    const html = render(detail());
    expect(html).toMatch(/<button[^>]*class="approve"[^>]*>Approve<\/button>/);
    expect(html).not.toMatch(/<button[^>]*disabled[^>]*>Approve/);
  });

  it("blocks approval while a cited record does not resolve", () => {
    const html = render(detail({ evidence: [], unresolved_evidence_ids: [evidence.evidence_id] }));
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Approve<\/button>/);
    expect(html).toContain("Not found in the evidence index");
  });

  it("shows a recorded decision instead of the buttons", () => {
    const decided = detail({
      status: "approved",
      decision: {
        job_id: "job-20261220T000000Z-20261221T000000Z",
        finding_id: "finding-aaaaaaaaaaaaaaaaaaaaaaaa",
        verdict: "approved",
        decided_at: "2026-12-22T03:00:00Z",
        note: HOSTILE,
      },
    });
    const html = render(decided);
    expect(html).not.toContain("<button");
    expect(html).toContain("2026-12-22 03:00 UTC");
    expect(html).not.toMatch(/<(img|script)[\s>]/);
  });
});
