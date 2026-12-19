# Fixtures

**Everything in this folder is synthetic.** No record was copied from abuse.ch.

## Why synthetic

URLhaus and ThreatFox data is free only for not-for-profit use under abuse.ch's fair-use terms
(<https://abuse.ch/terms-of-use/>, effective 4 Nov 2025, last updated 21 Oct 2026, read
2026-12-20). Those terms grant no open licence for these two feeds and forbid derivative works
without consent, so real responses are not committed. If live ingestion is enabled later, real
snapshots go to S3 or the git-ignored `datasets/snapshots/`, never here.

## What the files contain

- Response bodies shaped like the documented API responses (attribution: field names and value
  formats from the abuse.ch API documentation, <https://urlhaus-api.abuse.ch/> and
  <https://threatfox.abuse.ch/api/>, read 2026-12-20). Descriptive fields such as
  `threat_type_desc` hold illustrative text, not abuse.ch wording.
- Indicators only from reserved space, so they never point at a real system:
  - domains under `.example`, `.test`, `.invalid` or `example.com/.net/.org` (RFC 2606, RFC 6761)
  - IPv4 in 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24 (RFC 5737); IPv6 in 2001:db8::/32 (RFC 3849)
  - hashes are digests of the strings `threatlens-synthetic-payload-1` and `-2`
- Malware names (`SynthLoader`, `SynthRAT`) and reporters are made up.
- Deliberately bad entries (missing field, bad timestamp, out-of-range confidence, unsupported
  type) and one tag that reads like a prompt injection. That tag is data and must stay data.

`tests/test_fixtures.py` enforces the reserved-space rule and the pinned hashes.

## Frozen

`manifest.json` pins each file's SHA-256 and its synthetic retrieval time. `.gitattributes` stops
git from rewriting line endings. To change a fixture, edit it and update its hash in the manifest
in the same change.
