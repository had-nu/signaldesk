# SignalDesk CTI

<p align="center">
  <img src="static/icon.png" alt="SignalDesk CTI radar icon" width="120" height="120">
</p>

Local-first research desk for personal cyber threat intelligence. Independent implementation with no proprietary code, assets, interface, or license reused.

## Interface (v0.2.0)

Muted neutral colours, restrained sage accents, a compact sidebar and a responsive intelligence feed (one, two or three columns). Use **Dim theme** to switch to a soft dark palette; your preference is retained in your browser. The interface keeps the v0.1.1 visual design; v0.2.0 adds progressive content extraction and applies the automatic schema migration described below.

## Run locally

Requirements: Python 3.10+ with SQLite FTS5 (normally included), internet access for live feed collection, and a browser. No pip packages, containers, API keys or external AI service required for the base application; an optional package adds PDF text extraction (see below).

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
2. **Overview:** collect items and search their titles, excerpts, categories and explicit identifiers, plus any extracted summaries, public full text or PDF text. Filter by category and analyst review status. Results load 50 at a time, most relevant first when a search is active (pinned events first), with a Load more control. The total match count is shown. A match line identifies the publication and content type where the query matched, including the PDF page when available. Select one or more events with the checkboxes to run a bulk extraction job or export a consolidated Markdown collection; selection survives loading more pages, and “Select all matching” works across pagination. Search ignores common English words and matches plain words of five or more letters by prefix, so "attack" also finds "attacks". Identifiers such as `CVE-2024-1234` and `T1566.001` are matched exactly. All other terms must occur in the same publication. Analyst notes and evidence claims are not searched. Boolean operators and negation are not supported.
3. **Inspect:** open an event to compare original publications, dates, source ratings and association reasons. Original links remain available. Separate an incorrectly grouped publication (unless evidence is already linked to it).
4. **Research queue:** pin events, add analytical notes/hypotheses, and change review status. The notes are saved only when you press Save notes.
5. **Watchlists & PIRs:** persist a keyword query and priority. Open matching events on demand. Search uses the same rules as Overview, including AND matching of terms within the same publication; there are no background notifications.
6. **Evidence register:** associate a claim with a publication and manually evaluate its credibility, recording corroboration, contradictions or uncertainty. This is not an automated assessment. Export an event's notes, sources, timestamps and evidence as Markdown.

## Progressive content extraction (SPEC-01)

Version 0.2.0 adds progressive content extraction:

- A transactional schema migration (`PRAGMA user_version = 4`) introduces `publication_content`, `publication_documents`, extraction jobs, a retrieval cache and an FTS5 index for enriched content. Existing databases migrate in place and existing content is backfilled into the search index; legacy feed content is retained as an L1 snippet and is never reclassified as full text. Feed text previously labelled full text only because of its length is retained but demoted to L2. Restricted HTML bodies written by the earlier extractor are removed because their provenance cannot distinguish a public preview from embedded subscriber-only JSON-LD text; retained feed snippets and summaries remain.
- Content levels L0–L3 are stored per publication. The overview and event dialog show the best available level for each event and publication.
- Individual publications can be enriched from the event dialog. The job preserves the feed snippet, retrieves the selected public HTML page, extracts the main article text and preserves headings and lists. Explicitly labelled summaries are stored as L2; ambiguous or paywalled extraction is partial. L3 is assigned only when the available evidence indicates a complete article. A long feed description is not treated as full text: L3 feed content requires an explicit full-content feed element such as `content:encoded`, Atom `content` or JSON Feed `content_html`.
- A detected access restriction takes precedence over JSON-LD metadata. If the visible page is gated, `articleBody` and similar embedded full-text fields are ignored, so subscriber-only content is neither stored nor displayed. Restricted HTML bodies produced by earlier releases are removed by the schema migration; feed snippets and public summaries are kept.
- Explicitly linked public PDF documents (at most five per publication) are retrieved separately, bounded by a 25 MiB response limit. Title, URL, size, page count and SHA-256 hash are recorded. A publication URL that is itself a PDF is handled the same way. Machine-readable PDFs are parsed when the optional `pypdf` dependency is installed; scanned, encrypted and unsupported documents keep their reference and reason. PDF failures never discard article content.
- A publisher access policy rejects non-public destinations, revalidates redirects, honours `robots.txt`, applies size, time and redirect limits, and pins validated DNS answers for the HTTP client. Retrieval never bypasses authentication, paywalls or CAPTCHAs.
- Successful responses are cached for seven days and revalidated with `ETag` and `Last-Modified`. The cache records HTML validity and whether linked-document discovery ran, so enabling PDF retrieval after an HTML-only run performs the missing document pass. A failed refresh leaves previously stored content available.
- Search now covers extracted summaries, public full text and PDF text in addition to feed content. Restricted content is excluded from indexed results, and each result reports the publication and content type where the query matched, including a PDF page when the extractor recorded page markers.
- The overview supports bulk selection with checkboxes. “Select displayed” covers the loaded pages; “Select all matching” resolves the active filters on the server across pagination, up to 200 events. The selection bar shows the number of events and associated publications, allows individual removal, and starts one extraction job with optional force-refresh and PDF retrieval. Job progress, per-publication failures and restrictions are visible, and pending work can be cancelled while completed content is retained. A job is limited to 500 publications and operates on a stable snapshot of event identifiers.
- Selected events can be exported as one UTF-8 Markdown collection with a title, content mode (best available, executive summaries and snippets, snippets only, or metadata only) and optional documents, analyst notes, evidence and source register. Best available writes only the highest available representation per publication, so a full text or PDF does not repeat its feed snippet or summary. Executive summaries writes publisher summaries and falls back to snippets when no summary is available. The document preserves event order and publication identifiers, distinguishes publisher content from analyst material, and includes a coverage table, provenance, content hashes and a limitations section with recorded restriction and failure reasons. Identical full text or PDF document hashes are written once while every source reference is retained. The export is generated locally and implies no redistribution rights.

Install the optional PDF parser to enable text extraction:

```bash
pip install -r requirements-pdf.txt
```

Without it, PDF references and hashes are still recorded and the rest of the application works normally. `SPEC-01.md` contains the full specification, roadmap and acceptance criteria.

## Design

Python standard-library HTTP server (loopback only), SQLite with full-text search, responsive HTML/CSS/JavaScript UI. A single process owns ingestion, storage and the dashboard. No cloud service is required; feed requests, selected publication pages and links to original articles use the public Internet. Enrichment retrieves only the publication selected by the analyst, not linked articles or the publisher's wider site.

### Correlation rules

- Canonical URL normalisation removes common tracking parameters. Duplicate publication URLs from the same source are not inserted twice.
- Exact content hashes and identical URLs across sources are grouped, with individual publication provenance retained.
- Candidate groups also use title-token Jaccard similarity over a 10-day window, with a boost when both publications explicitly mention the same CVE. A minimum shared-token count and score are required. The 500 most recent matching candidates are compared.
- Group membership is provisional, not proof that publications describe the same event. Publications whose titles carry different CVE identifiers are kept in separate events; a shared CVE is still only a candidate signal. Human review and manual separation are supported. A common source may syndicate several publications: source count is not independent corroboration.
- Tags are heuristic word-boundary keyword categories; extracted CVE and ATT&CK-shaped identifiers are textual mentions, not validated MITRE mappings. The demo uses fictional identifiers. Existing records keep the categories assigned at collection time; run `python3 -m signaldesk --recategorize` after an update changes the category rules.
- The initial release does not generate summaries with an LLM, automatically infer threat actor attribution, or apply source credibility automatically.

### Implementation limits

The source list is a small starting set, not a comprehensive CTI catalogue. Actual feed accessibility depends on the publisher and your network; collection failures are visible. RSS updates to previously imported URLs are not version-tracked in this release. Article text is limited to 30,000 characters per item, feed responses to 4 MiB and 500 entries; stored text is not a forensic image. Enrichment fetches only the selected publication page, with a 5 MiB response limit, a 15-second timeout, at most five redirects and two retries. Extracted text is capped at 250,000 characters. Bulk extraction and collection export accept at most 200 events and 500 publications; the selected event identifiers are snapshotted when a job is created. A collection export includes only completed stored content and completed feed snippets; restricted, failed and unsupported bodies are reported in the limitations section instead of being written into the document. Un-enriched feed bodies are treated as L1 snippets, while a feed item without a body remains L0. HTML extraction is a heuristic: navigation removal, main-content selection and completeness scoring can miss text or retain unrelated material, and L3 is an evidence label rather than a guarantee that the publisher made the whole article public. Search is keyword-based and ranks matches by relevance (SQLite bm25); results are paginated 50 at a time. Only content stored as completed is searchable; restricted, failed or pending extraction remains visible in the event dialog but does not produce a full-text search hit. Clustering uses a bounded heuristic and can produce false merges or missed matches. The app is single-user and intended only for trusted local operation. It checks local Host/Origin, rejects non-public feed and enrichment destinations, validates every redirect, pins the validated DNS addresses for each enrichment request, sanitises displayed content, and does not execute feed or publication HTML. These safeguards are not a substitute for a security audit; do not expose the server to other networks, and only add sources you trust. No LLM is connected.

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
