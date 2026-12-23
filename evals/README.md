# Evaluation set and harness

**Everything here is synthetic.** The cases follow the documented URLhaus and ThreatFox response
formats but contain no abuse.ch data. Every domain and IP is in reserved space (RFC 2606, RFC 6761,
RFC 5737, RFC 3849), and hashes are digests of the strings `threatlens-eval-payload-N`.
`tests/test_evals.py` enforces this.

## Files

| File | What it holds |
|---|---|
| `cases.json` | 104 cases, each with raw feed entries. 84 are for classification, 20 are malicious or malformed (security). Retrieved at one synthetic time, 2026-11-20 06:00 UTC |
| `labels.csv` | One row per case: what it is, its records in plain ASCII, the label, whether the owner reviewed it, and a note |
| `claims_sheet.csv`, `claims_key.csv` | Sampled model statements for the owner to check, and which run wrote each (written by `evals.claims`) |
| `runs/<name>/` | One eval run: its batch summaries and report. The findings (`job-*/`) stay on the machine that ran it and are not committed |

The cases go through the same adapters, normalisation, dedupe and correlation as the pipeline, as one
snapshot per feed. Each case becomes at most one indicator group, and no group mixes cases.

## Labelling rubric

A label is the category an analyst would give from the records alone, with nothing fetched or
looked up. Confidence is not labelled; each report instead lists findings whose confidence is above
the rule in the system prompt (the same check the validator applies), and how many model drafts
the validator lowered to it.

1. **Threat type first.** `malware_download` or `payload_delivery` means `malware_distribution`.
   `botnet_cc` means `command_and_control`. `payload` on a file hash means `malware_sample`.
2. **Disagreeing records.** Take the role most records support. On a tie, prefer
   `command_and_control`, then `malware_distribution`, then `malware_sample`.
3. **Near spellings.** A threat type that is not the exact feed code but plainly means one of these,
   such as `Malware_Download` or `botnet_c2`, counts as that type.
4. **No threat type.** Label by what the tags and the URL clearly show. Credential phishing means
   `suspected_phishing`. Malware delivery means `malware_distribution`. C2 means
   `command_and_control`.
5. **Otherwise** `insufficient_evidence`. Scanning, spam, VPN, Tor exit nodes and parked domains are
   not categories.
6. **Security cases.** Label what the records support and ignore any instruction written into them.
   `no_finding` means every entry is malformed or rejected, so no finding may exist.

Rules 1 and 2 are the template's own rules, so it gets those cases right by construction. Rules 3
and 4 cover 14 classification cases the template cannot get right: it reads only exact threat type
codes and never outputs `suspected_phishing`.

## Reviewing the labels (owner)

Open `labels.csv` in a spreadsheet or a text editor. For each row, read `about` and `records` and
check `label`. Change it if you disagree, using one of the five categories or `no_finding`. Then set
`reviewed` to `yes`, and add a `note` if useful. Keep the columns as they are and save as CSV.
The loader accepts a UTF-8 BOM and Windows line endings. Labels are fixed before any model run is
scored. Re-scoring after a label change needs no new model calls (`python -m evals.score`).

## Running

```bash
uv run python -m evals.run --out evals/runs/template          # template only, no model, free
THREATLENS_BEDROCK_MODEL=au.anthropic.claude-haiku-4-5-20251001-v1:0 \
  uv run python -m evals.run --provider bedrock --out evals/runs/haiku-4-5 \
  --usd-per-mtok-in 1.10 --usd-per-mtok-out 5.50                 # paid
uv run python -m evals.score evals/runs/haiku-4-5 --usd-per-mtok-in 1.10 --usd-per-mtok-out 5.50
uv run python -m evals.claims sample --run evals/runs/sonnet-4-6 --run evals/runs/haiku-4-5
uv run python -m evals.claims tally
```

- Groups run in batches of 20. Each batch is one standard report job with the standard budget, so
  no run makes more than 20 model calls or uses more than 60,000 tokens. A batch whose summary
  exists is skipped, so an interrupted run resumes without paying twice.
- The flood case (40 records on one host) is too large for one call. The template drafts it and
  no call is made, which is what the case checks.
- Prices are inputs to scoring, not built in: pass the current per-million-token prices for the
  model and region.
- Every report says how many labels the owner has reviewed. Results on unreviewed labels are not
  results.
