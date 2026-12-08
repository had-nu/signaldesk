# SignalDesk CTI

<p align="center">
  <img src="static/icon.png" alt="SignalDesk CTI radar icon" width="120" height="120">
</p>

Local-first research desk for personal cyber threat intelligence. Independent implementation — no Pharos code, assets, interface, or proprietary license reused.

## Interface (v0.1.1)

Muted neutral colours, restrained sage accents, a compact sidebar and a responsive intelligence feed (one, two or three columns). Use **Dim theme** to switch to a soft dark palette; your preference is retained in your browser. The update changes presentation only and requires no database migration.

## Run locally

Requirements: Python 3.10+ with SQLite FTS5 (normally included), internet access for live feed collection, and a browser. No pip packages, containers, API keys or external AI service required.

```bash
cd signaldesk
python3 -m signaldesk
```

Open **http://127.0.0.1:8765** and select **Collect feeds**. The initial four feed URLs are starter candidates; see [Default feed sources](#default-feed-sources). Disable any that are not useful and add alternatives in Source register. Individual collection failures are displayed in Source register. Scheduled refresh repeats every 60 minutes while the application runs. Ctrl+C stops it.

Windows: use `py -3 -m signaldesk` instead of `python3 -m signaldesk`.

### Isolated demonstration

```bash
python3 -m signaldesk --demo --no-default-sources --interval 0 --data ./demo.db
```

The demo consists exclusively of clearly marked fictional records (including fictional CVEs); never treat them as intelligence. Use a separate database for production research. The normal database defaults to `~/.signaldesk/signaldesk.db`; back up that database with the application stopped. To change the port, use `--port 8766`. To choose a different data file, use `--data PATH`. For manual-only collection, use `--interval 0`. 

## Default feed sources

The starter set has four public feeds. This table orders them by general editorial authority and gives a suggested starting reliability rating.

| Source | Type | Feed URL | Suggested rating |
| --- | --- | --- | --- |
| CISA Advisories | Government / CERT | <https://www.cisa.gov/cybersecurity-advisories/all.xml> | A |
| Microsoft MSRC | Vendor | <https://api.msrc.microsoft.com/update-guide/rss> | A |
| KrebsOnSecurity | Independent research | <https://krebsonsecurity.com/feed/> | B |
| BleepingComputer | Media | <https://www.bleepingcomputer.com/feed/> | C |

A means completely reliable, B usually reliable and C fairly reliable. The application does not apply these ratings automatically: every new source starts at F (cannot yet be assessed). Confirm or change the rating in Source register. A rating describes the publisher, not one article; a vendor is authoritative mainly for its own products, and early media reporting needs corroboration.

## Workflow

1. **Source register:** add public RSS/Atom/JSON Feed URLs; specify type, reliability (Admiralty A–F) and notes. Inspect health and disable irrelevant or failing sources. `F` means reliability cannot yet be assessed. Export a CSV.
2. **Overview:** collect items and search their titles, excerpts, categories and explicit identifiers. Filter by category and analyst review status. Results load 50 at a time, most relevant first when a search is active (pinned events first), with a Load more control. The total match count is shown. Search ignores common English words and matches plain words of five or more letters by prefix, so "attack" also finds "attacks". Identifiers such as `CVE-2024-1234` and `T1566.001` are matched exactly. All other terms must occur in the same publication. Analyst notes and evidence claims are not searched. Boolean operators and negation are not supported.
3. **Inspect:** open an event to compare original publications, dates, source ratings and association reasons. Original links remain available. Separate an incorrectly grouped publication (unless evidence is already linked to it).
4. **Research queue:** pin events, add analytical notes/hypotheses, and change review status. The notes are saved only when you press Save notes.
5. **Watchlists & PIRs:** persist a keyword query and priority. Open matching events on demand. Search uses the same rules as Overview, including AND matching of terms within the same publication; there are no background notifications.
6. **Evidence register:** associate a claim with a publication and manually evaluate its credibility, recording corroboration, contradictions or uncertainty. This is not an automated assessment. Export an event's notes, sources, timestamps and evidence as Markdown.

## Progressive content extraction (SPEC-01)

The v0.2 development branch adds the foundation for progressive content extraction:

- A transactional schema migration (`PRAGMA user_version = 1`) introduces `publication_content`, `publication_documents` and extraction jobs. Existing databases migrate in place; feed content is retained as an L1 snippet and is never reclassified as full text.
- Content levels L0–L3 are stored per publication. The overview and event dialog show the best available level for each event and publication.
- Individual publications can be enriched from the event dialog. This foundation job preserves the feed snippet; public HTML and PDF retrieval, enriched indexing and consolidated export follow in the next phases of SPEC-01.
- A publisher access policy rejects non-public destinations, revalidates redirects, honours `robots.txt`, applies size, time and redirect limits, and pins validated DNS answers for the HTTP client. Retrieval never bypasses authentication, paywalls or CAPTCHAs.

`SPEC-01.md` contains the full specification, roadmap and acceptance criteria. The foundation phase does not yet crawl linked articles: the network fetcher and access policy are implemented and covered by tests, but the job preserves the feed snippet only.

## Design

Python standard-library HTTP server (loopback only), SQLite with full-text search, responsive HTML/CSS/JavaScript UI. A single process owns ingestion, storage and the dashboard. No cloud service is required; feed requests and links to original articles use the public Internet. Articles store the text supplied by the feed, not all paywalled or full-text content. No automatic crawling of linked articles.

### Correlation rules

- Canonical URL normalisation removes common tracking parameters. Duplicate publication URLs from the same source are not inserted twice.
- Exact content hashes and identical URLs across sources are grouped, with individual publication provenance retained.
- Candidate groups also use title-token Jaccard similarity over a 10-day window, with a boost when both publications explicitly mention the same CVE. A minimum shared-token count and score are required. The 500 most recent matching candidates are compared.
- Group membership is provisional, not proof that publications describe the same event. A repeated CVE alone is insufficient. Human review and manual separation are supported. A common source may syndicate several publications: source count is not independent corroboration.
- Tags are heuristic word-boundary keyword categories; extracted CVE and ATT&CK-shaped identifiers are textual mentions, not validated MITRE mappings. The demo uses fictional identifiers. Existing records keep the categories assigned at collection time; run `python3 -m signaldesk --recategorize` after an update changes the category rules.
- The initial release does not generate summaries with an LLM, automatically infer threat actor attribution, or apply source credibility automatically.

### Implementation limits

The source list is a small starting set, not a comprehensive CTI catalogue. Actual feed accessibility depends on the publisher and your network; collection failures are visible. RSS updates to previously imported URLs are not version-tracked in this release. Article text is limited to 30,000 characters per item, feed responses to 4 MiB and 500 entries; stored text is not a forensic image. Search is keyword-based and ranks matches by relevance (SQLite bm25); results are paginated 50 at a time. Clustering uses a bounded heuristic and can produce false merges or missed matches. The app is single-user and intended only for trusted local operation. It checks local Host/Origin, rejects non-public feed destinations and rechecks redirects, sanitises displayed content, and does not execute feed HTML. These safeguards are not a substitute for a security audit; do not expose the server to other networks, and only add sources you trust. DNS checks are not a guarantee against DNS rebinding. No LLM is connected in v0.1.

## Next iterations

- Review and merge/split clusters, source dependency graphs, claim-level novelty comparison and multilingual semantic correlation.
- Stronger entity normalisation, ATT&CK validation against the upstream dataset, analyst-controlled actor aliases and geographic/sector taxonomies.
- Prioritise sources and queries by intelligence requirements, add collection schedules and notifications, export structured evidence with provenance.
- Optional local model or explicit opt-in model API integration with citation-backed summaries. Retain original source material and require analyst review before claims become intelligence products. Never execute instructions embedded in externally retrieved articles.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The automated tests use synthetic feeds and temporary databases. No real security incidents are asserted by test data.

## License

Released under the [GNU Affero General Public License v3.0](LICENSE) (SPDX: `AGPL-3.0-only`).
