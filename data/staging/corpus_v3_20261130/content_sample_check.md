# Content sample check – corpus v3 staging (30/11/2026)

Script: `tools_session1/content_sample_check.py` (seed 20261130) → `content_sample_check.csv`, `content_sample_diffs.txt`.

## What was checked
- Sample: 20 ready documents, stratified by processing path: vbpl with articles 5, vbpl without articles 2, vbpl with appendix 2, VBHN 2, tvpl 3, override/fallback 2, attachment appended 2, precedents 2.
- Reference: the raw source record (vbpl HTML from HF th1nhng0, tvpl text from HF nhn309261, original attachment, saved precedent page), extracted with a parser **independent** of the pipeline (regex HTML strip, Word's own .txt export, `pdftotext`).
- Comparison: word-level alignment (case/punctuation-insensitive) over the reference body; every difference ≥ 3 words read by hand; all numbers in the reference body must survive.
- This tests pipeline damage (normalization, cuts at "./.", appendix split/append, overrides, wrong-document fallback). It does **not** prove the source equals the official text.

## Result
All 20 documents are faithful to their source after review; 2 pipeline defects were found, 1 fixed.

| Verdict | Docs | Notes |
|---|---|---|
| PASS (automatic) | 12 | coverage ≥ 99.5 %, no lost number |
| PASS after review | 6 | 032020ttbtp, 172025ttbkhcn: differences are normalization repairing split syllables ("trư ở ng" → "trưởng"); 082023ttbtp: reference extractor split "Điều 15" → "1 5", staging correct, plus the added "Số:" header; 1848qdbtp: only table-cell order differs between `pdftotext` and PyMuPDF, nothing lost; anle032016al, anle052016al: only website menu and comments, removed on purpose |
| Defect, **fixed** | 1 | 4425qdbtp: Word footnotes were lost (python-docx skips `footnotes.xml`). Same in 169qdbtp and 71qdbtp: 307 footnotes in total, mostly legal-basis notes of TTHC appendices. `attachment_text` now appends them as a "Chú thích:" block; recheck: tail gap 1554 → 1 word |
| Defect, known limit | 1 | 2802025ndcp: superscript footnote markers glued to the word ("bản chính1"). Corpus-wide about 200 real cases (most "word+digit" hits are form codes such as CT01, HK02, which must stay). Not auto-fixed (risk of splitting codes); minor effect on BM25 for those tokens |

## For the reviewers (PR checklist): every document
The sample above only covers pipeline damage. Before the corpus is frozen, **every** document must be checked against the **official** text (vbpl.vn "Văn bản gốc" PDF / Công báo; for tvpl-only docs and treaties, the Công báo or the ministry portal), not against the staging sources.

Tracker: `official_review_tracker.csv` – 649 rows (584 national + 65 local), one per document, sorted by priority:

| Priority | Docs | Why first |
|---|---:|---|
| P1_recovered_or_override | 58 | text taken from another source, an attachment or a page copy (incl. the 7 recovered on 30/11; 5722004qdbtp ends at "Xem tiếp Công báo số 30 + 31") |
| P2_appendix_or_no_articles | 131 | appendix split/append or no "Điều" structure (cut points most likely wrong here) |
| P3_standard | 395 | regular parsed documents |
| P4_local_disabled | 65 | local docs, not indexed yet (phase 2) |

Per document, fill: `reviewer`, `official_source` (URL or Công báo số), `metadata_ok` (number, date, issuer, validity), `text_ok` (title, first/middle/last article, every number in one article, appendix present and complete), `problem_where`, `note`. Suggested split: by group (G1 194, G2 208, G3 182), P1 first; a document with `text_ok = no` blocks the freeze until fixed in staging.
