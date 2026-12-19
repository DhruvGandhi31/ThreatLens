# ThreatLens

**Turns public threat-intelligence feeds into evidence-backed findings that a person reviews before
anything is published.**

![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

---

## What is ThreatLens?

Security communities publish free lists of things linked to cyberattacks: suspicious web links,
domains, server addresses and the fingerprints of malicious files. Analysts use these lists to
protect their networks.

The lists are useful but messy. They are large, written in different formats, sometimes wrong, and
occasionally deliberately poisoned. ThreatLens is a pipeline that:

1. **Collects** entries from two public feeds, [URLhaus](https://urlhaus.abuse.ch/) and
   [ThreatFox](https://threatfox.abuse.ch/).
2. **Validates and standardises** every entry, so the same thing is always written the same way.
3. **Keeps a record of where every piece of data came from** and when.
4. **Drafts a short finding** for each group of related entries, using an AI model, and checks
   in code that every claim cites real evidence.
5. **Puts each finding in front of a person**, who approves or rejects it. Nothing is published or
   blocked automatically.

## Ground rules

ThreatLens is built around a few rules that the code enforces, not just the documentation:

- **It never touches what is listed.** It never opens a listed link, looks up a listed domain or
  downloads a listed file. Listed items are handled as plain text only.
- **Every claim needs evidence.** A finding must cite the exact feed records it is based on, and
  those citations are checked automatically.
- **Facts and guesses are kept apart.** "ThreatFox lists this domain" is a fact. "This may be a
  phishing site" is an inference. They are stored in separate fields.
- **A listing is not proof.** Appearing on a feed does not mean a site or a person is malicious.
- **People make the decisions.** A human approves every finding.
- **Feed data is treated as hostile.** Feed text can contain anything, including text written to
  trick an AI model. It is validated, and it is always handled as data, never as instructions.

## How it works

```mermaid
flowchart LR
    A["Public feeds<br/>URLhaus, ThreatFox"] --> B["Read and validate"]
    B --> C["Standardise"]
    C --> D["Remove duplicates,<br/>keep the source trail"]
    D --> E["Group related<br/>indicators"]
    E --> F["AI drafts<br/>a finding"]
    F --> G["Code checks<br/>every citation"]
    G --> H["Human review"]
    H --> I["Export<br/>Markdown / JSON"]
```

### Current status

ThreatLens is a work in progress.

| Part | Status |
|---|---|
| Reading and validating URLhaus and ThreatFox data | Done |
| Standardising links, domains, IP addresses and file hashes | Done |
| Scheduled collection and storage in the cloud (AWS) | Planned |
| Duplicate removal with a full source trail | Planned |
| AI-drafted findings with automatic citation checks | Planned |
| Review web app and export | Planned |
| Measured accuracy and cost | Planned |

## Why standardising matters

The same indicator can be written many ways. Without one standard form, the system could not tell
that two feeds are talking about the same thing. These are real outputs from ThreatLens:

| What the feed says | What ThreatLens stores | Why |
|---|---|---|
| `hxxp://CDN.Example[.]com:80/files/report%2epdf` | `http://cdn.example.com/files/report.pdf` | Undoes "defanging", lower-cases the host, drops the default port, decodes a safe character |
| `Bücher.Example.` | `xn--bcher-kva.example` | International names get their standard ASCII form |
| `198.51.100.23:8443` | IP `198.51.100.23`, port `8443` | Address and port are stored separately |
| `::ffff:192.0.2.1` | `192.0.2.1` | An IPv4 address written in IPv6 form |
| `1544BF8DBAEF93598472C3F64D9115D3` | `1544bf8dbaef93598472c3f64d9115d3` | File fingerprints are compared in lower case |
| `http://login.example@evil.example/` | host is `evil.example` | The real destination is after the `@`, not the look-alike before it |
| `010.1.1.1` | rejected | Different software reads this as different addresses |
| `http://evil.example\@good.example/` | rejected | Browsers and other tools disagree on where this goes |

Entries that cannot be trusted are rejected one by one with a short reason code. One bad entry never
stops the rest from being processed.

## Key terms

| Term | Meaning |
|---|---|
| **Indicator** | A clue linked to malicious activity: a web link (URL), domain, IP address or file hash. Also called an IOC (indicator of compromise). |
| **Feed** | A public list of indicators, published and updated by a security community. |
| **File hash** | A fingerprint of a file (MD5, SHA-1 or SHA-256). The same file always has the same fingerprint. |
| **Defanging** | Writing a link so it can't be clicked by accident, for example `hxxp://evil[.]example`. |
| **Provenance** | The source trail: which feed listed something, under which record, when it was first seen and when it was collected. |
| **Finding** | A short, reviewable summary about a group of related indicators, with cited evidence. |

## Getting started

You need [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/), a Python project tool.
uv installs the right Python version (3.12) for you.

```sh
# 1. Get the code
git clone https://github.com/DhruvGandhi31/ThreatLens.git
cd ThreatLens

# 2. Install uv if you don't have it (or see the uv website for other options)
python -m pip install --user uv

# 3. Install Python 3.12 and all dependencies into a local .venv folder
uv sync

# 4. Run the tests
uv run pytest
```

If `uv` is not found after step 2, use `python -m uv` in place of `uv` (for example,
`python -m uv sync`).

### Try it

Standardise an indicator:

```sh
uv run python -c "from ingestion.adapters import IndicatorType; from pipeline.normalise import normalise; print(normalise(IndicatorType.URL, 'hxxp://CDN.Example[.]com:80/files/report%2epdf').value)"
```

```text
http://cdn.example.com/files/report.pdf
```

Read the bundled sample feeds:

```sh
uv run python -c "from ingestion.adapters import ADAPTERS; from ingestion.fixtures import load_manifest, load_snapshot; [print(e.source, len(r.records), 'records,', len(r.rejections), 'rejected') for e in load_manifest().fixtures for r in [ADAPTERS[e.source].parse(load_snapshot(e))]]"
```

```text
urlhaus 6 records, 2 rejected
threatfox 8 records, 3 rejected
```

The rejected entries are planted on purpose: a missing link, an unreadable date, an impossible
confidence score and an unsupported type.

### Code quality checks

```sh
uv run ruff check .            # lint
uv run ruff format --check .   # formatting
```

Every test runs with network access blocked, so the suite also proves that ThreatLens never reaches
out to anything it reads.

## Project structure

```text
ThreatLens/
├── ingestion/
│   ├── adapters/        Readers for each feed (URLhaus, ThreatFox) behind one shared interface
│   └── fixtures.py      Loads the sample feed files and checks they have not been altered
├── pipeline/
│   └── normalise/       Standardises URLs, domains, IP addresses and file hashes
├── datasets/fixtures/   Sample feed files (synthetic, see below)
├── tests/               Automated tests
└── docs/                Architecture, threat model, evaluation results, runbook
```

## About the sample data

The sample feed files in `datasets/fixtures/` are **made up**. They match the layout of real URLhaus
and ThreatFox responses, but every domain and address comes from ranges reserved for documentation,
such as `.example` domains and `192.0.2.x` addresses. They can never point at a real system.

Real abuse.ch data is not included because its
[terms of use](https://abuse.ch/terms-of-use/) allow free use only for not-for-profit purposes and do
not allow republishing. Using the live feeds requires a free abuse.ch Auth-Key.

## Tech stack

**In use:** Python 3.12, Pydantic (data validation), idna (international domain names), pytest,
Ruff, uv.

**Planned:**
- AWS: EventBridge Scheduler, Lambda, SQS, S3, DynamoDB, managed with Terraform
- Claude on Amazon Bedrock, and an optional local model through Ollama for development
- LangGraph for the drafting workflow
- FastAPI and React with TypeScript for the review app

## Cloud resources and costs

ThreatLens does not create any cloud resources yet, so running it costs nothing and there is
nothing to remove. Setup and teardown steps will be added here when cloud components are added.

## Documentation

- [Architecture and design decisions](docs/architecture.md)
- [Threat model](docs/threat-model.md)
- [Evaluation results](docs/evaluation.md)
- [Runbook](docs/runbook.md)
- [Sample data notes](datasets/fixtures/README.md)

## License

[MIT](LICENSE)
