Proponho implementar isto como uma única feature composta por dois módulos complementares: **Progressive Content Extraction** e **Bulk Intelligence Export**.

A especificação abaixo considera a arquitetura atual do SignalDesk — Python, SQLite FTS5, frontend JavaScript e execução local — e preserva as funcionalidades já existentes. Mantive a especificação em inglês, em consonância com o código e a documentação do repositório.

# **SPEC-01 — Progressive Content Extraction & Bulk Intelligence Export**

| Attribute      | Description                                     |
| -------------- | ----------------------------------------------- |
| Project        | SignalDesk CTI                                  |
| Status         | Draft 0.1                                       |
| Priority       | P1                                              |
| Target release | v0.2.0 (proposed)                               |
| License        | AGPL-3.0                                        |
| Architecture   | Local-first                                     |
| Dependencies   | Standard library preferred; optional PDF parser |
| Feature branch | `feat/progressive-content-extraction`           |

## **1. Purpose**

Extend SignalDesk beyond feed aggregation by enabling the progressive collection, local storage, indexing and consolidated export of publicly accessible intelligence publications.

The feature shall minimise the need for analysts to navigate individual publisher websites during intelligence collection and preliminary analysis, while preserving source provenance, content integrity and access restrictions.

The system shall retrieve the most complete content legitimately available without bypassing paywalls, authentication requirements or publisher access controls.

## **2. Objectives**

- OBJ-01 — Retrieve the most complete publicly available publication content.
- OBJ-02 — Preserve snippets at every extraction level.
- OBJ-03 — Discover and extract relevant publicly available PDF reports.
- OBJ-04 — Support the selection of multiple intelligence events.
- OBJ-05 — Export selected events into a consolidated Markdown document.
- OBJ-06 — Enable full-text search across enriched publications.
- OBJ-07 — Preserve analytical notes, evidence and publication provenance.
- OBJ-08 — Avoid unnecessary repeated requests to external sources.

## **3. Scope**

### **3.1. In scope**

| ID     | Capability                                |
| ------ | ----------------------------------------- |
| CAP-01 | Progressive content extraction            |
| CAP-02 | HTML article extraction                   |
| CAP-03 | Public PDF discovery and extraction       |
| CAP-04 | Executive summary and abstract extraction |
| CAP-05 | Snippet preservation                      |
| CAP-06 | Local content caching                     |
| CAP-07 | Content integrity verification            |
| CAP-08 | Full-text indexing                        |
| CAP-09 | Multiple event selection                  |
| CAP-10 | Bulk extraction jobs                      |
| CAP-11 | Consolidated Markdown export              |
| CAP-12 | Extraction status and error tracking      |

### **3.2. Out of scope**

- Paywall circumvention;
- Authentication to restricted publisher websites;
- CAPTCHA circumvention;
- Automated AI-generated summaries;
- JavaScript-based browser rendering;
- OCR for scanned PDF documents;
- Automated threat actor attribution;
- Scheduled email dissemination;
- PDF report generation;
- Redistribution of collected copyrighted material.

PDF **ingestion** belongs to this release. PDF **report export** and email dissemination should follow in subsequent iterations.

## **4. Functional architecture**

\#chatgpt-mermaid-\_r_8rq\_{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:16px;fill:rgb(237, 237, 237);}@keyframes edge-animation-frame{from{stroke-dashoffset:0;}}@keyframes dash{to{stroke-dashoffset:0;}}#chatgpt-mermaid-\_r_8rq\_ .edge-animation-slow{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 50s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_8rq\_ .edge-animation-fast{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 20s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_8rq\_ .error-icon{fill:rgb(48, 48, 48);}#chatgpt-mermaid-\_r_8rq\_ .error-text{fill:rgb(237, 237, 237);stroke:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ .edge-thickness-normal{stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .edge-thickness-thick{stroke-width:3.5px;}#chatgpt-mermaid-\_r_8rq\_ .edge-pattern-solid{stroke-dasharray:0;}#chatgpt-mermaid-\_r_8rq\_ .edge-thickness-invisible{stroke-width:0;fill:none;}#chatgpt-mermaid-\_r_8rq\_ .edge-pattern-dashed{stroke-dasharray:3;}#chatgpt-mermaid-\_r_8rq\_ .edge-pattern-dotted{stroke-dasharray:2;}#chatgpt-mermaid-\_r_8rq\_ .marker{fill:rgb(175, 175, 175);stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8rq\_ .marker.cross{stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8rq\_ svg{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:16px;}#chatgpt-mermaid-\_r_8rq\_ p{margin:0;}#chatgpt-mermaid-\_r_8rq\_ .label{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ .cluster-label text{fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ .cluster-label span{color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ .cluster-label span p{background-color:transparent;}#chatgpt-mermaid-\_r_8rq\_ .label text,#chatgpt-mermaid-\_r_8rq\_ span{fill:rgb(237, 237, 237);color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ .node rect,#chatgpt-mermaid-\_r_8rq\_ .node circle,#chatgpt-mermaid-\_r_8rq\_ .node ellipse,#chatgpt-mermaid-\_r_8rq\_ .node polygon,#chatgpt-mermaid-\_r_8rq\_ .node path{fill:rgb(19, 33, 54);stroke:rgb(31, 78, 148);stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .rough-node .label text,#chatgpt-mermaid-\_r_8rq\_ .node .label text,#chatgpt-mermaid-\_r_8rq\_ .image-shape .label,#chatgpt-mermaid-\_r_8rq\_ .icon-shape .label{text-anchor:middle;}#chatgpt-mermaid-\_r_8rq\_ .node .katex path{fill:#000;stroke:#000;stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .rough-node .label,#chatgpt-mermaid-\_r_8rq\_ .node .label,#chatgpt-mermaid-\_r_8rq\_ .image-shape .label,#chatgpt-mermaid-\_r_8rq\_ .icon-shape .label{text-align:center;}#chatgpt-mermaid-\_r_8rq\_ .node.clickable{cursor:pointer;}#chatgpt-mermaid-\_r_8rq\_ .root .anchor path{fill:rgb(175, 175, 175)!important;stroke-width:0;stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8rq\_ .arrowheadPath{fill:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8rq\_ .edgePath .path{stroke:rgb(175, 175, 175);stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .flowchart-link{stroke:rgb(175, 175, 175);fill:none;}#chatgpt-mermaid-\_r_8rq\_ .edgeLabel{background-color:rgb(14, 14, 14);text-align:center;}#chatgpt-mermaid-\_r_8rq\_ .edgeLabel p{background-color:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8rq\_ .edgeLabel rect{opacity:0.5;background-color:rgb(14, 14, 14);fill:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8rq\_ .labelBkg{background-color:rgba(14, 14, 14, 0.5);}#chatgpt-mermaid-\_r_8rq\_ .cluster rect{fill:rgb(48, 48, 48);stroke:rgba(255, 255, 255, 0.15);stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .cluster text{fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ .cluster span{color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ div.mermaidTooltip{position:absolute;text-align:center;max-width:200px;padding:2px;font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:12px;background:rgb(48, 48, 48);border:1px solid rgba(255, 255, 255, 0.15);border-radius:2px;pointer-events:none;z-index:100;}#chatgpt-mermaid-\_r_8rq\_ .flowchartTitleText{text-anchor:middle;font-size:18px;fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8rq\_ rect.text{fill:none;stroke-width:0;}#chatgpt-mermaid-\_r_8rq\_ .icon-shape,#chatgpt-mermaid-\_r_8rq\_ .image-shape{background-color:rgb(14, 14, 14);text-align:center;}#chatgpt-mermaid-\_r_8rq\_ .icon-shape p,#chatgpt-mermaid-\_r_8rq\_ .image-shape p{background-color:rgb(14, 14, 14);padding:2px;}#chatgpt-mermaid-\_r_8rq\_ .icon-shape .label rect,#chatgpt-mermaid-\_r_8rq\_ .image-shape .label rect{opacity:0.5;background-color:rgb(14, 14, 14);fill:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8rq\_ .label-icon{display:inline-block;height:1em;overflow:visible;vertical-align:-0.125em;}#chatgpt-mermaid-\_r_8rq\_ .node .label-icon path{fill:currentColor;stroke:revert;stroke-width:revert;}#chatgpt-mermaid-\_r_8rq\_ .node .neo-node{stroke:rgb(31, 78, 148);}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node rect,#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].cluster rect,#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node polygon{stroke:url(#chatgpt-mermaid-\_r_8rq\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].swimlane.cluster rect{filter:none;}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node path{stroke:url(#chatgpt-mermaid-\_r_8rq\_-gradient);stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node .outer-path{filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node .neo-line path{stroke:rgb(31, 78, 148);filter:none;}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node circle{stroke:url(#chatgpt-mermaid-\_r_8rq\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].node circle .state-start{fill:#000000;}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].icon-shape .icon{fill:url(#chatgpt-mermaid-\_r_8rq\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8rq\_ [data-look="neo"].icon-shape .icon-neo path{stroke:url(#chatgpt-mermaid-\_r_8rq\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8rq\_ .node text{font-size:14px;font-weight:600;letter-spacing:normal;fill:rgb(153, 206, 255);}#chatgpt-mermaid-\_r_8rq\_ .edgeLabels text{font-size:13px;font-weight:600;letter-spacing:-0.08px;fill:rgb(153, 206, 255);}#chatgpt-mermaid-\_r_8rq\_ .node tspan[font-weight="normal"],#chatgpt-mermaid-\_r_8rq\_ .edgeLabels tspan[font-weight="normal"]{font-weight:600;}#chatgpt-mermaid-\_r_8rq\_ .edgeLabel .label rect{opacity:1;rx:13px;ry:13px;fill:rgb(0, 14, 26);stroke:rgb(26, 62, 95);stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .node rect,#chatgpt-mermaid-\_r_8rq\_ .node circle,#chatgpt-mermaid-\_r_8rq\_ .node ellipse,#chatgpt-mermaid-\_r_8rq\_ .node polygon,#chatgpt-mermaid-\_r_8rq\_ .node path{fill:rgb(0, 40, 77);stroke:rgba(255, 255, 255, 0.1);stroke-width:1px;}#chatgpt-mermaid-\_r_8rq\_ .node rect{rx:16px;ry:16px;}#chatgpt-mermaid-\_r_8rq\_ .mermaid-decision .label-container{fill:rgb(0, 14, 26);stroke:rgb(26, 62, 95);stroke-dasharray:2px,2px;}#chatgpt-mermaid-\_r_8rq\_ .edgePaths .flowchart-link{stroke:rgb(175, 175, 175);stroke-width:1px;stroke-linecap:round;stroke-linejoin:round;}#chatgpt-mermaid-\_r_8rq\_ .marker{fill:rgb(175, 175, 175);stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8rq\_ :root{--mermaid-font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;}Feed CollectorPublication RegisterExtraction QueueProgressive ExtractorHTML ExtractorPDF ExtractorSummary & Snippet ExtractorContent StoreSQLite FTS5 IndexIntelligence WorkspaceBulk Export EngineMarkdown Document

The extraction subsystem shall remain separate from the existing event correlation engine and shall not require an external AI service.

### **4.1. Proposed project structure**

```
signaldesk/
├── signaldesk.py
├── core.py
├── extraction/
│   ├── __init__.py
│   ├── orchestrator.py
│   ├── fetcher.py
│   ├── access_policy.py
│   ├── html_extractor.py
│   ├── pdf_extractor.py
│   ├── metadata.py
│   └── jobs.py
├── exporters/
│   ├── __init__.py
│   └── markdown.py
├── static/
│   ├── index.html
│   ├── app.js
│   ├── style.css
│   └── icon.png
├── tests/
│   ├── test_extraction.py
│   ├── test_access_policy.py
│   ├── test_pdf.py
│   ├── test_bulk_export.py
│   ├── test_migration.py
│   └── ...
├── requirements-pdf.txt
├── README.md
└── LICENSE
```

The existing application entry point shall remain unchanged:

```
python3 -m signaldesk
```

## **5. Progressive Content Extraction**

### **5.1. Content levels**

L3

**Full text**

Complete publicly accessible HTML or PDF publication.

L2

**Partial text**

Publisher-provided executive summary, abstract or public excerpt.

L1

**Snippet**

Feed description or publicly accessible publication preview.

L0

**Metadata only**

Title, publisher, URL and available dates.

Extraction depth, not a measure of source credibility.

Content levels shall be cumulative.

A publication classified as L3 shall retain available L2 and L1 content, rather than replacing those elements.

### **5.2. Extraction algorithm**

\#chatgpt-mermaid-\_r_8sl\_{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:16px;fill:rgb(237, 237, 237);}@keyframes edge-animation-frame{from{stroke-dashoffset:0;}}@keyframes dash{to{stroke-dashoffset:0;}}#chatgpt-mermaid-\_r_8sl\_ .edge-animation-slow{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 50s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_8sl\_ .edge-animation-fast{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 20s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_8sl\_ .error-icon{fill:rgb(48, 48, 48);}#chatgpt-mermaid-\_r_8sl\_ .error-text{fill:rgb(237, 237, 237);stroke:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ .edge-thickness-normal{stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .edge-thickness-thick{stroke-width:3.5px;}#chatgpt-mermaid-\_r_8sl\_ .edge-pattern-solid{stroke-dasharray:0;}#chatgpt-mermaid-\_r_8sl\_ .edge-thickness-invisible{stroke-width:0;fill:none;}#chatgpt-mermaid-\_r_8sl\_ .edge-pattern-dashed{stroke-dasharray:3;}#chatgpt-mermaid-\_r_8sl\_ .edge-pattern-dotted{stroke-dasharray:2;}#chatgpt-mermaid-\_r_8sl\_ .marker{fill:rgb(175, 175, 175);stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8sl\_ .marker.cross{stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8sl\_ svg{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:16px;}#chatgpt-mermaid-\_r_8sl\_ p{margin:0;}#chatgpt-mermaid-\_r_8sl\_ .label{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ .cluster-label text{fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ .cluster-label span{color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ .cluster-label span p{background-color:transparent;}#chatgpt-mermaid-\_r_8sl\_ .label text,#chatgpt-mermaid-\_r_8sl\_ span{fill:rgb(237, 237, 237);color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ .node rect,#chatgpt-mermaid-\_r_8sl\_ .node circle,#chatgpt-mermaid-\_r_8sl\_ .node ellipse,#chatgpt-mermaid-\_r_8sl\_ .node polygon,#chatgpt-mermaid-\_r_8sl\_ .node path{fill:rgb(19, 33, 54);stroke:rgb(31, 78, 148);stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .rough-node .label text,#chatgpt-mermaid-\_r_8sl\_ .node .label text,#chatgpt-mermaid-\_r_8sl\_ .image-shape .label,#chatgpt-mermaid-\_r_8sl\_ .icon-shape .label{text-anchor:middle;}#chatgpt-mermaid-\_r_8sl\_ .node .katex path{fill:#000;stroke:#000;stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .rough-node .label,#chatgpt-mermaid-\_r_8sl\_ .node .label,#chatgpt-mermaid-\_r_8sl\_ .image-shape .label,#chatgpt-mermaid-\_r_8sl\_ .icon-shape .label{text-align:center;}#chatgpt-mermaid-\_r_8sl\_ .node.clickable{cursor:pointer;}#chatgpt-mermaid-\_r_8sl\_ .root .anchor path{fill:rgb(175, 175, 175)!important;stroke-width:0;stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8sl\_ .arrowheadPath{fill:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8sl\_ .edgePath .path{stroke:rgb(175, 175, 175);stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .flowchart-link{stroke:rgb(175, 175, 175);fill:none;}#chatgpt-mermaid-\_r_8sl\_ .edgeLabel{background-color:rgb(14, 14, 14);text-align:center;}#chatgpt-mermaid-\_r_8sl\_ .edgeLabel p{background-color:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8sl\_ .edgeLabel rect{opacity:0.5;background-color:rgb(14, 14, 14);fill:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8sl\_ .labelBkg{background-color:rgba(14, 14, 14, 0.5);}#chatgpt-mermaid-\_r_8sl\_ .cluster rect{fill:rgb(48, 48, 48);stroke:rgba(255, 255, 255, 0.15);stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .cluster text{fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ .cluster span{color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ div.mermaidTooltip{position:absolute;text-align:center;max-width:200px;padding:2px;font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:12px;background:rgb(48, 48, 48);border:1px solid rgba(255, 255, 255, 0.15);border-radius:2px;pointer-events:none;z-index:100;}#chatgpt-mermaid-\_r_8sl\_ .flowchartTitleText{text-anchor:middle;font-size:18px;fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8sl\_ rect.text{fill:none;stroke-width:0;}#chatgpt-mermaid-\_r_8sl\_ .icon-shape,#chatgpt-mermaid-\_r_8sl\_ .image-shape{background-color:rgb(14, 14, 14);text-align:center;}#chatgpt-mermaid-\_r_8sl\_ .icon-shape p,#chatgpt-mermaid-\_r_8sl\_ .image-shape p{background-color:rgb(14, 14, 14);padding:2px;}#chatgpt-mermaid-\_r_8sl\_ .icon-shape .label rect,#chatgpt-mermaid-\_r_8sl\_ .image-shape .label rect{opacity:0.5;background-color:rgb(14, 14, 14);fill:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8sl\_ .label-icon{display:inline-block;height:1em;overflow:visible;vertical-align:-0.125em;}#chatgpt-mermaid-\_r_8sl\_ .node .label-icon path{fill:currentColor;stroke:revert;stroke-width:revert;}#chatgpt-mermaid-\_r_8sl\_ .node .neo-node{stroke:rgb(31, 78, 148);}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node rect,#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].cluster rect,#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node polygon{stroke:url(#chatgpt-mermaid-\_r_8sl\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].swimlane.cluster rect{filter:none;}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node path{stroke:url(#chatgpt-mermaid-\_r_8sl\_-gradient);stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node .outer-path{filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node .neo-line path{stroke:rgb(31, 78, 148);filter:none;}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node circle{stroke:url(#chatgpt-mermaid-\_r_8sl\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].node circle .state-start{fill:#000000;}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].icon-shape .icon{fill:url(#chatgpt-mermaid-\_r_8sl\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8sl\_ [data-look="neo"].icon-shape .icon-neo path{stroke:url(#chatgpt-mermaid-\_r_8sl\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8sl\_ .node text{font-size:14px;font-weight:600;letter-spacing:normal;fill:rgb(153, 206, 255);}#chatgpt-mermaid-\_r_8sl\_ .edgeLabels text{font-size:13px;font-weight:600;letter-spacing:-0.08px;fill:rgb(153, 206, 255);}#chatgpt-mermaid-\_r_8sl\_ .node tspan[font-weight="normal"],#chatgpt-mermaid-\_r_8sl\_ .edgeLabels tspan[font-weight="normal"]{font-weight:600;}#chatgpt-mermaid-\_r_8sl\_ .edgeLabel .label rect{opacity:1;rx:13px;ry:13px;fill:rgb(0, 14, 26);stroke:rgb(26, 62, 95);stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .node rect,#chatgpt-mermaid-\_r_8sl\_ .node circle,#chatgpt-mermaid-\_r_8sl\_ .node ellipse,#chatgpt-mermaid-\_r_8sl\_ .node polygon,#chatgpt-mermaid-\_r_8sl\_ .node path{fill:rgb(0, 40, 77);stroke:rgba(255, 255, 255, 0.1);stroke-width:1px;}#chatgpt-mermaid-\_r_8sl\_ .node rect{rx:16px;ry:16px;}#chatgpt-mermaid-\_r_8sl\_ .mermaid-decision .label-container{fill:rgb(0, 14, 26);stroke:rgb(26, 62, 95);stroke-dasharray:2px,2px;}#chatgpt-mermaid-\_r_8sl\_ .edgePaths .flowchart-link{stroke:rgb(175, 175, 175);stroke-width:1px;stroke-linecap:round;stroke-linejoin:round;}#chatgpt-mermaid-\_r_8sl\_ .marker{fill:rgb(175, 175, 175);stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8sl\_ :root{--mermaid-font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;}Publication receivedPreserve metadata andsnippetAccess permitted?Preserve available contentExtract public HTMLDiscover relevant publicPDFsExtract available PDF textComplete content found?Assign L3Public summary available?Assign L2Snippet available?Assign L1Assign L0Store and indexNoYesYesNoYesNoYesNo

### **5.3. Reference pseudocode**

```
def enrich_publication(publication):    result = preserve_feed_content(publication)    if not access_policy.allows(publication.url):        return persist(result, reason="access_restricted")    response = fetch_public_resource(publication.url)    if response.access_restricted:        return persist(result, reason=response.reason)    html_content = extract_public_html(response)    result.add_available_snippet(html_content.snippet)    result.add_summary(html_content.executive_summary)    result.add_full_text(html_content.full_text)    for document in discover_relevant_pdfs(response):        if not access_policy.allows(document.url):            result.record_restriction(document)            continue        pdf_result = extract_public_pdf(document)        result.add_document(pdf_result)    result.level = determine_best_available_level(result)    result.validate_provenance()    result.compute_content_hashes()    persist(result)    update_search_index(result)    return result
```

Failure to retrieve one resource shall not prevent the processing of other permitted resources associated with the publication.

## **6. Functional requirements**

### **6.1. Feed and snippet processing**

| ID     | Requirement                                                                                           |
| ------ | ----------------------------------------------------------------------------------------------------- |
| FR-001 | Preserve the original feed-provided description or preview.                                           |
| FR-002 | Extract snippets independently of full-text content.                                                  |
| FR-003 | If the feed provides no snippet, attempt to obtain a public meta description or introductory excerpt. |
| FR-004 | Record the origin of each snippet.                                                                    |
| FR-005 | Retain publisher-provided full text when available directly in the feed.                              |
| FR-006 | Represent unavailable snippets explicitly rather than generating artificial text.                     |

An excerpt derived from the first paragraphs of a public article shall be identified as a **derived excerpt**, not as a publisher-provided summary.

### **6.2. HTML extraction**

| ID     | Requirement                                                                       |
| ------ | --------------------------------------------------------------------------------- |
| FR-007 | Retrieve publicly accessible HTML using HTTP(S).                                  |
| FR-008 | Identify the main article content and preserve paragraph structure.               |
| FR-009 | Remove navigation, advertisements, scripts, cookie banners and unrelated content. |
| FR-010 | Preserve headings, lists and useful textual structure.                            |
| FR-011 | Identify explicitly labelled executive summaries, abstracts and key findings.     |
| FR-012 | Assign L3 only when sufficient evidence indicates that the article is complete.   |
| FR-013 | Treat ambiguous or incomplete extraction as partial content.                      |

A successful HTTP 200 response shall not automatically establish that the full article is available.

### **6.3. PDF extraction**

| ID     | Requirement                                                               |
| ------ | ------------------------------------------------------------------------- |
| FR-014 | Recognise direct links to publicly accessible PDF documents.              |
| FR-015 | Discover relevant PDFs explicitly associated with the source publication. |
| FR-016 | Validate document type before parsing.                                    |
| FR-017 | Extract text from machine-readable PDFs.                                  |
| FR-018 | Preserve page references when available.                                  |
| FR-019 | Record document title, URL, size and SHA-256 hash of retrieved bytes.     |
| FR-020 | Identify encrypted, scanned or unsupported PDFs.                          |
| FR-021 | Continue processing other publications when PDF extraction fails.         |

PDF discovery shall be restricted to documents directly associated with the publication. It shall not initiate indiscriminate crawling of the publisher's website.

### **6.4. Dependency policy**

Python's standard library remains sufficient for the base application.

PDF text extraction may introduce an optional open-source dependency, such as `pypdf`.

```
pip install -r requirements-pdf.txt
```

If the dependency is unavailable, the application shall continue operating normally, retaining the PDF reference and marking its extraction as unavailable.

## **7. Access policy and security**

This is a mandatory component of the feature, not an optional improvement.

### **7.1. Publisher access restrictions**

| Condition                        | Required behaviour                            |
| -------------------------------- | --------------------------------------------- |
| Public article                   | Extract available content                     |
| Public PDF                       | Extract permitted content                     |
| Metered paywall                  | Retain publicly available preview             |
| Subscription paywall             | Retain snippet and public summary             |
| Authentication required          | Stop extraction                               |
| CAPTCHA                          | Stop extraction                               |
| `robots.txt` disallows retrieval | Stop automated retrieval                      |
| HTTP 401 / 403                   | Stop extraction for the resource              |
| HTTP 429                         | Respect `Retry-After` and postpone collection |
| Network failure                  | Apply bounded retry policy                    |
| Invalid TLS certificate          | Reject connection                             |

The application shall not use proxy rotation, fabricated crawler identities, authentication cookies, paywall-removal services or alternate publisher endpoints intended to circumvent restrictions.

### **7.2. Application security requirements**

| ID     | Requirement                                                                                                                                       |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| SEC-01 | Accept HTTP and HTTPS destinations only.                                                                                                          |
| SEC-02 | Block private, loopback, link-local and reserved network destinations.                                                                            |
| SEC-03 | Validate all redirects against the access policy.                                                                                                 |
| SEC-04 | Protect document requests against DNS rebinding by connecting only to validated destination addresses while preserving TLS hostname verification. |
| SEC-05 | Enforce response size, redirect and execution-time limits.                                                                                        |
| SEC-06 | Never execute JavaScript or embedded document code.                                                                                               |
| SEC-07 | Process external HTML and PDFs as untrusted input.                                                                                                |
| SEC-08 | Escape external content before rendering in the frontend.                                                                                         |
| SEC-09 | Prevent external publications from issuing commands or triggering application actions.                                                            |
| SEC-10 | Preserve the existing localhost-only architecture.                                                                                                |
| SEC-11 | Respect access restrictions and source-specific collection policies.                                                                              |
| SEC-12 | Prevent automatic network retrieval when opening exported documents.                                                                              |

**Important:** the current SignalDesk network validation already provides some SSRF protection, but its DNS rebinding limitation must be addressed before expanding automated document retrieval.

## **8. Data model**

### **8.1. Existing entities**

The following entities shall remain intact:

- `sources`
- `stories`
- `articles`
- `watches`
- `evidence`

Content enrichment shall not modify existing event identifiers, correlation fingerprints, analyst notes or evidence relationships.

### **8.2. New entity:&#x20;**`publication_content`

| Field               | Type     | Description                                  |
| ------------------- | -------- | -------------------------------------------- |
| `id`                | INTEGER  | Primary key                                  |
| `article_id`        | INTEGER  | Associated publication                       |
| `content_type`      | TEXT     | Snippet, summary, full text or PDF           |
| `content_format`    | TEXT     | Feed, HTML, PDF or plain text                |
| `content_level`     | TEXT     | L0–L3                                        |
| `text_content`      | TEXT     | Extracted textual content                    |
| `origin_url`        | TEXT     | Resource from which the content was obtained |
| `retrieved_at`      | DATETIME | Collection timestamp in UTC                  |
| `content_hash`      | TEXT     | SHA-256 of extracted text                    |
| `word_count`        | INTEGER  | Number of extracted words                    |
| `extractor_version` | TEXT     | Extraction implementation version            |
| `status`            | TEXT     | Extraction outcome                           |
| `error_reason`      | TEXT     | Failure or restriction reason                |
| `is_truncated`      | BOOLEAN  | Indicates truncation                         |
| `created_at`        | DATETIME | Local record creation                        |

### **8.3. New entity:&#x20;**`publication_documents`

| Field               | Description                               |
| ------------------- | ----------------------------------------- |
| `id`                | Document identifier                       |
| `article_id`        | Associated publication                    |
| `url`               | Public document URL                       |
| `title`             | Document title                            |
| `mime_type`         | Validated content type                    |
| `file_hash`         | SHA-256 of original bytes                 |
| `file_size`         | Original response size                    |
| `page_count`        | Number of pages, if known                 |
| `retrieved_at`      | Retrieval timestamp                       |
| `extraction_status` | Extraction outcome                        |
| `local_path`        | Optional path to cached original document |

### **8.4. New entity:&#x20;**`extraction_jobs`

Stores asynchronous bulk or individual extraction operations.

Required attributes:

- Job identifier;
- Selected publication identifiers;
- Job creation and completion timestamps;
- Total, completed, failed and restricted publication counts;
- Job state;
- Cancellation status;
- Error information.

### **8.5. Entity relationships**

\#chatgpt-mermaid-\_r_8t1\_{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:16px;fill:rgb(237, 237, 237);}@keyframes edge-animation-frame{from{stroke-dashoffset:0;}}@keyframes dash{to{stroke-dashoffset:0;}}#chatgpt-mermaid-\_r_8t1\_ .edge-animation-slow{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 50s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_8t1\_ .edge-animation-fast{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 20s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-\_r_8t1\_ .error-icon{fill:rgb(48, 48, 48);}#chatgpt-mermaid-\_r_8t1\_ .error-text{fill:rgb(237, 237, 237);stroke:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8t1\_ .edge-thickness-normal{stroke-width:1px;}#chatgpt-mermaid-\_r_8t1\_ .edge-thickness-thick{stroke-width:3.5px;}#chatgpt-mermaid-\_r_8t1\_ .edge-pattern-solid{stroke-dasharray:0;}#chatgpt-mermaid-\_r_8t1\_ .edge-thickness-invisible{stroke-width:0;fill:none;}#chatgpt-mermaid-\_r_8t1\_ .edge-pattern-dashed{stroke-dasharray:3;}#chatgpt-mermaid-\_r_8t1\_ .edge-pattern-dotted{stroke-dasharray:2;}#chatgpt-mermaid-\_r_8t1\_ .marker{fill:rgb(175, 175, 175);stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8t1\_ .marker.cross{stroke:rgb(175, 175, 175);}#chatgpt-mermaid-\_r_8t1\_ svg{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;font-size:16px;}#chatgpt-mermaid-\_r_8t1\_ p{margin:0;}#chatgpt-mermaid-\_r_8t1\_ .entityBox{fill:rgb(19, 33, 54);stroke:rgb(31, 78, 148);}#chatgpt-mermaid-\_r_8t1\_ .relationshipLabelBox{fill:rgb(48, 48, 48);opacity:0.7;background-color:rgb(48, 48, 48);}#chatgpt-mermaid-\_r_8t1\_ .relationshipLabelBox rect{opacity:0.5;}#chatgpt-mermaid-\_r_8t1\_ .labelBkg{background-color:rgba(48, 48, 48, 0.5);}#chatgpt-mermaid-\_r_8t1\_ .edgeLabel{background-color:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8t1\_ .edgeLabel .label rect{fill:rgb(14, 14, 14);}#chatgpt-mermaid-\_r_8t1\_ .edgeLabel .label text{fill:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8t1\_ .edgeLabel .label{fill:rgb(31, 78, 148);font-size:14px;}#chatgpt-mermaid-\_r_8t1\_ .label{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;color:rgb(237, 237, 237);}#chatgpt-mermaid-\_r_8t1\_ .edge-pattern-dashed{stroke-dasharray:8,8;}#chatgpt-mermaid-\_r_8t1\_ .node rect,#chatgpt-mermaid-\_r_8t1\_ .node circle,#chatgpt-mermaid-\_r_8t1\_ .node ellipse,#chatgpt-mermaid-\_r_8t1\_ .node polygon{fill:rgb(19, 33, 54);stroke:rgb(31, 78, 148);stroke-width:1px;}#chatgpt-mermaid-\_r_8t1\_ .relationshipLine{stroke:rgb(175, 175, 175);stroke-width:1px;fill:none;}#chatgpt-mermaid-\_r_8t1\_ .marker{fill:none!important;stroke:rgb(175, 175, 175)!important;stroke-width:1;}#chatgpt-mermaid-\_r_8t1\_ [data-look=neo].labelBkg{background-color:rgba(48, 48, 48, 0.5);}#chatgpt-mermaid-\_r_8t1\_ .node .neo-node{stroke:rgb(31, 78, 148);}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node rect,#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].cluster rect,#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node polygon{stroke:url(#chatgpt-mermaid-\_r_8t1\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].swimlane.cluster rect{filter:none;}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node path{stroke:url(#chatgpt-mermaid-\_r_8t1\_-gradient);stroke-width:1px;}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node .outer-path{filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node .neo-line path{stroke:rgb(31, 78, 148);filter:none;}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node circle{stroke:url(#chatgpt-mermaid-\_r_8t1\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].node circle .state-start{fill:#000000;}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].icon-shape .icon{fill:url(#chatgpt-mermaid-\_r_8t1\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8t1\_ [data-look="neo"].icon-shape .icon-neo path{stroke:url(#chatgpt-mermaid-\_r_8t1\_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-\_r_8t1\_ :root{--mermaid-font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,Segoe UI,Helvetica,Apple Color Emoji,Arial,sans-serif,Segoe UI Emoji,Segoe UI Symbol;}SOURCESARTICLESSTORIESEVIDENCEPUBLICATION_CONTENTPUBLICATION_DOCUMENTSEXTRACTION_JOBSEXTRACTION_JOB_ITEMSpublishesgroupscontainsprovidesreferencescontainsprocesses

### **8.6. Migration policy**

The database migration shall:

- Preserve existing records;
- Introduce the new tables and indexes transactionally;
- Track the database schema version;
- Retain existing feed content as legacy content;
- Avoid automatically classifying legacy content as full text;
- Preserve original article identifiers and fingerprints;
- Be idempotent and safe to execute more than once.

Existing SignalDesk databases shall remain usable without requiring re-collection of all feeds.

## **9. Extraction status**

Content completeness and extraction outcome must be separate dimensions.

| Status        | Meaning                        |
| ------------- | ------------------------------ |
| `pending`     | Waiting for extraction         |
| `extracting`  | Extraction in progress         |
| `completed`   | Extraction finished            |
| `restricted`  | Access restriction encountered |
| `failed`      | Technical error                |
| `unsupported` | Unsupported content format     |
| `cancelled`   | User cancelled the operation   |

For example, a publication can have:

- Content level: `L1`;
- Extraction status: `restricted`;
- Reason: `subscription_paywall`;
- Snippet: available.

A restriction does not invalidate previously collected public content.

## **10. Caching and collection policy**

### **10.1. Default collection modes**

| Mode                 | Behaviour                                       | Default  |
| -------------------- | ----------------------------------------------- | -------- |
| Feed collection      | Collect metadata and feed content               | Enabled  |
| On-demand            | Enrich an individual publication                | Enabled  |
| Bulk extraction      | Enrich selected events and publications         | Enabled  |
| Watchlist extraction | Automatically enrich relevant watchlist matches | Disabled |

### **10.2. Initial operational limits**

These values are proposed defaults and shall be configurable where appropriate.

| Parameter                               | Default    |
| --------------------------------------- | ---------- |
| Concurrent extraction workers           | 4          |
| Concurrent requests per domain          | 1          |
| Minimum request interval per domain     | 2 seconds  |
| HTTP connection timeout                 | 15 seconds |
| HTML response limit                     | 5 MiB      |
| PDF response limit                      | 25 MiB     |
| PDF documents per publication           | 5          |
| Maximum redirects                       | 5          |
| Retry attempts for transient failures   | 2          |
| Maximum events per bulk selection       | 200        |
| Maximum publications per extraction job | 500        |
| Successful extraction cache TTL         | 7 days     |

The existing content shall remain accessible when an attempted refresh fails.

The extraction cache shall support conditional HTTP requests through `ETag` and `Last-Modified` when available.

An explicit user action shall permit re-extraction of an individual publication.

## **11. Full-text search integration**

The current SQLite FTS5 index primarily searches feed-provided text, titles, categories and identifiers.

The new implementation shall extend searchable content to include:

- Snippets;
- Publisher-provided summaries;
- Public article full text;
- Extracted PDF text.

### **11.1. Search principles**

- Search results remain grouped by intelligence event.
- All existing search semantics remain compatible.
- Terms matched in multiple documents must retain their publication association.
- Search indexes shall update after successful extraction.
- Restricted content shall not be represented as successfully indexed full text.
- Existing correlation relationships shall not change automatically as a side effect of enrichment.

Example:

```
Ukraine energy
```

An event may be returned because the terms occur within an associated PDF, even if they do not occur in the original feed snippet.

The interface should identify where the query matched:

```
MATCH: PDF document · Page 14
```

Page information shall only be displayed when the extractor can reliably determine it.

## **12. Bulk selection and export**

### **12.1. Selection requirements**

| ID     | Requirement                                                                      |
| ------ | -------------------------------------------------------------------------------- |
| FR-022 | Select individual intelligence events through checkboxes.                        |
| FR-023 | Select all currently displayed results.                                          |
| FR-024 | Select all matching filtered results across pagination, subject to batch limits. |
| FR-025 | Display the number of selected events and associated publications.               |
| FR-026 | Maintain selection when loading additional result pages.                         |
| FR-027 | Allow selection removal without opening event details.                           |
| FR-028 | Trigger bulk extraction for selected events.                                     |
| FR-029 | Export selected events into a single Markdown document.                          |
| FR-030 | Preserve event order, source attribution and associated evidence.                |
| FR-031 | Include extraction failures and restrictions in the export.                      |

Selection shall operate on a stable snapshot of event identifiers. New publications arriving during a collection job shall not silently expand the selected set.

### **12.2. Proposed interface**

### **Intelligence overview**

Interface proposal

All categories

3 events · 14 publications

Select all results

**Cyber threats targeting Ukrainian energy infrastructure**

Energy · Geopolitics · 4 publications

Full text

**European electricity sector — emerging risks**

Energy · 3 publications

Partial

**Russian campaigns against critical infrastructure**

Geopolitics · 7 publications

Snippet

**Disruption risks in natural gas supply chains**

Supply Chain · 2 publications

Full text

### **Export settings**

Best available content

Executive summaries and snippets

Snippets only

Metadata only

Include analyst notes

Include evidence register

&#x20;Export collection (.md)Interactive concept using fictional examples. The button copies an illustrative Markdown document; it does not invoke the application.

### **12.3. Export modes**

| Mode                | Included content                           |
| ------------------- | ------------------------------------------ |
| Best available      | L3 with fallback to L2, L1 or L0           |
| Executive summaries | Publisher summaries and snippets           |
| Snippets only       | Snippets and attribution                   |
| Metadata only       | Titles, URLs, dates and source information |

All modes shall preserve source provenance.

## **13. Markdown export specification**

The export shall produce a single UTF-8 encoded Markdown file.

### **13.1. Document structure**

```
# Intelligence Collection

## 1. Collection metadata

- Collection ID: COL-20261208-001
- Title: Ukraine conflict — Energy sector
- Generated at: 2026-12-08T17:00:00Z
- Search query: Ukraine energy
- Categories: All
- Export mode: Best available content
- Events selected: 12
- Publications included: 37

## 2. Collection coverage

| Content level | Publications |
| --- | ---: |
| Full text | 18 |
| Partial text | 11 |
| Snippet only | 7 |
| Metadata only | 1 |

## 3. Intelligence events

### EVT-000042 — Event title

- Status: Reading
- Categories: Energy, Geopolitics
- Publications: 3

#### PUB-000128 — Publication title

- Publisher: Source name
- Source ID: SRC-000004
- Source reliability: B
- Published at: ...
- Retrieved at: ...
- Original URL: ...
- Content level: L3
- Extraction status: Completed
- Extracted text SHA-256: ...

##### Snippet

Original feed snippet.

##### Executive summary

Publisher-provided summary.

##### Full text

Extracted publication content.

##### Associated documents

- Document title
- Document URL
- Document SHA-256
- Page references

#### Analyst notes

...

#### Evidence register

...

## 4. Source register

...

## 5. Collection limitations

- Restricted publications: ...
- Failed extractions: ...
- Unsupported documents: ...
- Truncated content: ...
```

### **13.2. Naming convention**

```
signaldesk-collection-<slug>-<timestamp>.md
```

Example:

```
signaldesk-collection-ukraine-energy-20261208T170000Z.md
```

### **13.3. Export integrity**

The export engine shall:

- Avoid silent omission of selected publications;
- Include explicit restriction and failure reasons;
- Preserve event and publication identifiers;
- Identify truncated content;
- Distinguish original publisher content from analyst notes;
- Distinguish publication dates from retrieval dates;
- Escape untrusted Markdown or embedded HTML where necessary;
- Prevent duplicate full-text sections when identical document hashes occur, while retaining every source reference.

The export is intended for local research. Its creation shall not imply permission to redistribute third-party content.

## **14. API specification**

The existing HTTP API shall remain backwards compatible.

| Method | Endpoint                           | Purpose                                   |
| ------ | ---------------------------------- | ----------------------------------------- |
| GET    | `/api/story/{id}`                  | Extended event detail with content levels |
| GET    | `/api/article/{id}/content`        | Retrieved publication content             |
| POST   | `/api/article/{id}/extract`        | Individual extraction                     |
| POST   | `/api/extraction/jobs`             | Create bulk extraction job                |
| GET    | `/api/extraction/jobs/{id}`        | Job status and progress                   |
| POST   | `/api/extraction/jobs/{id}/cancel` | Cancel pending work                       |
| POST   | `/api/export/collection`           | Generate consolidated Markdown            |

### **14.1. Bulk extraction request**

```
{
  "story_ids": [42, 43, 51],
  "force_refresh": false,
  "include_pdf": true
}
```

### **14.2. Job response**

```
{
  "job_id": "JOB-000018",
  "status": "extracting",
  "progress": {
    "total": 14,
    "completed": 8,
    "restricted": 2,
    "failed": 1,
    "pending": 3
  }
}
```

### **14.3. Export request**

```
{
  "title": "Ukraine conflict - Energy sector",
  "story_ids": [42, 43, 51],
  "format": "markdown",
  "content_mode": "best_available",
  "include_snippets": true,
  "include_summaries": true,
  "include_documents": true,
  "include_notes": true,
  "include_evidence": true,
  "include_source_register": true
}
```

The API shall only accept existing local publication or event identifiers for extraction. It shall not become a generic URL-fetching endpoint.

## **15. Non-functional requirements**

| ID      | Requirement                                                                      |
| ------- | -------------------------------------------------------------------------------- |
| NFR-001 | The application shall remain local-first.                                        |
| NFR-002 | Extraction shall not block the frontend.                                         |
| NFR-003 | Bulk operations shall expose progress and support cancellation.                  |
| NFR-004 | Collection shall use bounded concurrency.                                        |
| NFR-005 | Cached investigations shall remain accessible offline.                           |
| NFR-006 | Content provenance shall be preserved throughout the workflow.                   |
| NFR-007 | No external AI service shall be required.                                        |
| NFR-008 | Existing databases shall migrate without data loss.                              |
| NFR-009 | The application shall retain the existing visual identity and responsive layout. |
| NFR-010 | Failures shall be visible and shall never silently discard publications.         |
| NFR-011 | The existing automated tests shall continue passing.                             |

## **16. Test plan and acceptance criteria**

| ID    | Test scenario                     | Expected result                                     |
| ----- | --------------------------------- | --------------------------------------------------- |
| AC-01 | Feed contains complete article    | Full text and available snippet preserved           |
| AC-02 | Public HTML article               | L3 content retrieved                                |
| AC-03 | Public executive summary only     | L2 assigned                                         |
| AC-04 | Subscription paywall              | Available snippet retained; restriction recorded    |
| AC-05 | Public machine-readable PDF       | Text extracted and document hash recorded           |
| AC-06 | Scanned PDF                       | Reference retained; OCR requirement recorded        |
| AC-07 | PDF parser unavailable            | Base application continues operating                |
| AC-08 | Invalid TLS certificate           | Retrieval rejected                                  |
| AC-09 | Redirect to private address       | Request blocked                                     |
| AC-10 | DNS rebinding attempt             | Request blocked                                     |
| AC-11 | `robots.txt` restriction          | No prohibited retrieval performed                   |
| AC-12 | HTTP 429 response                 | Collection postponed according to policy            |
| AC-13 | Oversized document                | Processing stopped safely                           |
| AC-14 | Multiple event selection          | All selected event identifiers retained             |
| AC-15 | Selection across pagination       | No selected results lost                            |
| AC-16 | Bulk job with partial failures    | Successful content retained and failures reported   |
| AC-17 | Consolidated Markdown export      | All selected events represented                     |
| AC-18 | Identical PDF across publications | Content deduplicated; provenance retained           |
| AC-19 | Search within extracted PDF       | Associated event returned                           |
| AC-20 | Existing database migration       | No existing records lost                            |
| AC-21 | Repeated extraction               | Valid cached content reused                         |
| AC-22 | Malicious HTML payload            | No executable content rendered                      |
| AC-23 | Bulk extraction cancelled         | Pending requests cancelled; completed data retained |
| AC-24 | Existing regression test suite    | All existing tests pass                             |

Tests shall use controlled local fixtures and mocked network responses rather than relying on live third-party publishers.

## **17. Implementation roadmap**

**01**

**Foundation**

P1

Database migration, content models, extraction jobs and access policy.

**02**

**Progressive HTML extraction**

P1

Snippet preservation, main-content extraction, summary detection and fallback logic.

**03**

**PDF extraction**

P1

Document discovery, optional parser, resource limits and provenance.

**04**

**Search integration**

P1

Content indexing, search matches and extraction status.

**05**

**Bulk workspace**

P1

Multiple selection, queue management, progress and cancellation.

**06**

**Consolidated Markdown export**

P1

Export modes, provenance, analyst notes, evidence and limitations.

**07**

**Reporting and dissemination**

Future

PDF report generation, scheduled briefings and email delivery.

## **18. Git workflow**

```
main
 └── feat/progressive-content-extraction
      ├── Database migration
      ├── Access policy
      ├── HTML extraction
      ├── PDF extraction
      ├── Content indexing
      ├── Bulk selection
      ├── Markdown export
      └── Regression tests
```

Proposed commit sequence:

```
feat(storage): add publication content schema
feat(security): enforce document retrieval policy
feat(extraction): add progressive HTML extraction
feat(extraction): support public PDF documents
feat(search): index enriched publication content
feat(ui): add bulk event selection
feat(export): generate consolidated Markdown collections
test: cover extraction and export workflows
docs: document extraction policies and limitations
```

## **19. Definition of Done**

- Progressive extraction implemented.
- Snippet preservation implemented.
- Public HTML and PDF extraction supported.
- Publisher access restrictions respected.
- Content levels and extraction outcomes visible.
- Existing database migration validated.
- Enriched content searchable.
- Multiple events selectable across pagination.
- Bulk extraction operational.
- Consolidated Markdown export operational.
- Source provenance preserved.
- Existing and new automated tests passing.
- README updated.
- Release tagged as `v0.2.0`.

## **20. Future extensions**

Estas funcionalidades deverão aproveitar a infraestrutura criada nesta especificação, sem exigir a reconstrução do mecanismo de recolha:

| Feature                                    | Proposed specification |
| ------------------------------------------ | ---------------------- |
| PDF intelligence reports                   | SPEC-02                |
| Scheduled intelligence briefings           | SPEC-03                |
| Email dissemination                        | SPEC-03                |
| Advanced Boolean search                    | SPEC-04                |
| Entity normalisation and ATT&CK validation | SPEC-05                |
| Optional AI-assisted synthesis             | SPEC-06                |

A exportação em Markdown será particularmente útil porque estabelece um formato intermédio estruturado, portável e legível tanto por humanos como por modelos de linguagem.

**O princípio orientador deve permanecer: automatizar a recolha e a organização da informação, sem substituir o julgamento do analista.** Esta iteração resolverá o problema que identificaste sem transformar o SignalDesk numa plataforma desnecessariamente complexa ou dependente de IA.

A especificação foi preparada com base no código atual do repositório; nenhuma alteração de implementação foi efetuada.