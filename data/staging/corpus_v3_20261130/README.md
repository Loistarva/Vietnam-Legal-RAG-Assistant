# Corpus v3 staging – "Hôn nhân gia đình và hành chính tư pháp"

Staging snapshot for review – **not** the frozen corpus. Only `scripts/build_corpus_v3_chunks.py` (Corpus v3 union, separate `data/chunking_output_v3/` and v3 indexes) reads it; `parser/cleaned_texts`, `document_versions.json`, freeze hashes and the v1 indexes are unchanged.

**Files in git (TL review of PR #88):** only this README, `corpus_final_manifest.csv`, `text_versions.json` and `staging_asset.json`. Everything else listed below (texts, appendices, precedents, review CSVs) ships as the GitHub Release asset `corpus_v3_staging_20261130.zip` (702 files, SHA-256 pinned in `staging_asset.json`). Fetch it first:
`python scripts/fetch_corpus_v3_staging.py` (or `--zip <local copy>`). The full snapshot with history stays on branch `data/corpus-v3-staging` (closed PR #77, commit `edfade9`).

**For reviewers:** start with `official_review_tracker.csv` (every document, P1→P4), `proposed_not_ready.csv` (10 docs not usable), `scope_review_periph.csv` / `scope_review_g3.md` / `drops.csv` (what was removed and why), `content_sample_check.md` (automatic check + checklist). Texts: `txt/` (national), `local/txt/` (local, disabled), `precedents/`, appendices in `appendix/`.

**Rebuild:** this folder is the packaged output. The crawl/staging scripts are not in the repo (see "How this snapshot was built"); they need the raw inputs (HF parquet ~4.3 GB, attachments, án lệ pages) that are not committed either. The union chunks are rebuilt from this folder with `python -X utf8 scripts/build_corpus_v3_chunks.py`, which uses the repo parser `parser/parser.py`.

Sources: HF `th1nhng0/vietnamese-legal-documents` (vbpl, CC BY 4.0),
HF `nhn309261/vietnamese-legal-docs` (thuvienphapluat, CC BY 4.0), tapchitoaan.vn (án lệ),
HF `tmquan/anle-toaan-gov-vn` (CC BY 4.0, án lệ 82/2025). Attribution is required when redistributing.

## How this snapshot was built
The staging pipeline scripts were removed from the repo on 03/12/2026 (review on PR #77: scratch scripts with paths outside the repo, and a vendored copy of the parser). Their last committed version is PR #77 commit `278b224` (`git show 278b224:data/staging/corpus_v3_20261130/scripts/<name>.py`); Dev 5 keeps the working copy with the raw inputs. Order used:
1. `select_v3.py` – selection rules (vbpl linh_vuc + title rules + noise list) → `select_vbpl_raw.csv`
2. `build_corpus_v3.py` – HTML→TXT, tvpl fallback/extras (`extra_selection.json`), dedupe vs the 85, old article-marker rewrite, parse with the `origin/testing` parser (PR #76) → `txt/`, `manifest.csv`, `relationships.csv`, `parsed_scoped/`; hand drops (`SCOPE_DROPS`) → `drops.csv`
3. `fetch_anle.py`, `write_anle.py` – precedents → `precedents/`, `precedents_manifest.csv`; `stage_local.py` – local documents → `local/`
4. `normalize_txt.py` – artefact fixes only (invisible chars, homoglyphs, pipe-only lines, attachment placeholders, merged / letter-spaced syllables, `Số:` header for the parser); cumulative `normalization_log.csv`
5. `appendix_mode.py` – appendices cut by the parser → `appendix/*.json`, `appendix_manifest.csv`
6. `infer_status.py` – validity from vbpl relationships / VBHN base / `metadata_fixes.json` → `metadata_status.csv`
7. `assemble_final.py` → **`corpus_final_manifest.csv`** (column `readiness`)
8. `qa_check.py` → `qa_issues.csv`

One-off review tools (folder `tools_session1/` at the same commit) produced `topic_check.csv`, `scope_review_periph.csv`, `proposed_not_ready.csv` and `content_sample_check.md`. Manual corrections after the pipeline (03/12: three precedents, adoption TTHC validity) were applied directly to the files here and recorded in `metadata_fixes.json` / `precedents_manifest.csv`.

## Status (30/11/2026)
659 rows including local documents: ready 449 · ready_verify_status 135 · ready_local_disabled 65 · not_ready 10 (5 attachment_missing, 5 no_content).
Chrome fetch 30/11: 5 attachments added as `file:` append overrides (01/2017/NQ-HĐTP forms from vbpl.vn; QĐ 71/1848/169/4425-BTP TTHC appendices from tvpl). Files in `../corpus_crawl_2026-11-29/attachments/<doc_key>/` (outside the repo); .doc converted to .docx with Word (no antiword). Then 572/2004/QĐ-BTP recovered from offline tvpl:5516 and dp_1990qdubnd from tvpl page text (712001, `.txt` attachment support added). The 10 remaining not_ready docs are listed with what was tried and a proposed action in `proposed_not_ready.csv` (`tools_session1/write_proposed.py`) for the corpus PR.
Ready by non-local group: G1 194 · G2 208 · G3 182 (after GROUP_OVERRIDES in build_corpus_v3.py from tools_session1/topic_check.py → topic_check.csv, 0 mismatches; 110/2022/NĐ-CP and 142/QĐ-QLTA dropped as out_of_scope) (including 17 precedents). Scope review 30/11 dropped 44 docs (scope_review_g3.md). Dedupe needs number + issue date within 7 days; 'Không số' docs are never merged by number. Gap search 30/11 added 13 docs (vbpl_manual + new tvpl_manual in extra_selection.json).
RECOVER35 recovered 14 of 35 texts (after review: 5 were duplicates of docs already present, 1 dropped for personal data) from offline records. Both the national and local builds read `recovery_overrides.json`. Run `scripts/stage_local.py` after `scripts/write_anle.py` and before normalization when rebuilding. [Recovery evidence](recovery_report.md) · [APX16 evidence and coverage](appendix_fix_report.md). Hand-dropped selections and their reasons: `SCOPE_DROPS` in `scripts/build_corpus_v3.py` → `drops.csv`.

Peripheral scope review 30/11 (user-approved): 137 docs dropped (THADS outside current core, internal organisation, BHXH/medical admin, funds, hương ước…) via `scope_drops_periph.json`; review with reasons in `scope_review_periph.csv` (`tools_session1/scope_review_periph.py`). Content sample check 30/11: [content_sample_check.md](content_sample_check.md) (20 docs vs raw source; docx footnotes now extracted). Official-text review of every document: `official_review_tracker.csv` (649 rows, P1–P4).

## Known limits
- 101 ready docs have no "Điều" structure (old circulars) → chunker sliding-window fallback, document-level citation only.
- 135 ready docs (mostly tvpl/treaties) have no verified validity (`ready_verify_status`) → verify before as_of_date filtering.
- Superseded consolidated texts (VBHN) are marked `vbhn_superseded_by_newer`; exclude them at index time.
- Parser bugs ("CHỦ TỊCH QUỐC HỘI" case-insensitive; `find_articles` needing a capital after "Điều N.") fixed in PR #76 (merged into `testing` 01/12/2026); `parser/parser.py` is that parser. Hiến pháp 2013 now 120/120 articles.
- Superscript footnote markers can be glued to the preceding word ("bản chính1"), ~200 cases; not auto-fixed (form codes like CT01 must stay).
- Tone-mark placement (hoà/hòa, Uỷ/Ủy) is left as in the source; normalize on both index and query side in retrieval if needed.

## Union text versions (03/12/2026)
`text_versions.json` is read by `scripts/build_corpus_v3_chunks.py` when it merges this snapshot with the 85 core documents:
- `vbhn_text_versions`: 46 pairs of an indexed VBHN and its base document. The VBHN is the text in force from its signing date (`ngay_ban_hanh`); the base document's chunks get `effective_to = min(existing, signing date)`. The two copies are never both effective at the same `as_of_date`. `effective_date`/`validity_status` stay as published. Exception kept on purpose: 115/VBHN-VPQH (Luật THADS) has no indexed base, so it keeps the inherited start date.
- `union_drops`: exact duplicates removed from the union (NQ 326/2016 core excerpt, core Luật HNGĐ 1986, QĐ 120/2000/QĐ-CTN = the Hiệp định text).
- `procedure_versions`: the adoption TTHC publication chain of Bộ Tư pháp. Each decision republishes procedures of the previous one from its own effective date, so the previous records end there: 169/2021 → 2687/2023 (30/11/2023, all 15 procedures) → 71/2025 (10/01/2025, all) → 1848/2025 (01/07/2025, which also repeals 71, 2687 and 169 in Điều 2; their manifest rows are now `Hết hiệu lực toàn bộ`, `het_hieu_luc = 01/07/2025`) → 3671/2025 (01/01/2026, only 4 procedures: 1.003198, 2.001263, 2.002349, 2.002363 = 1848 appendix articles PL31–PL42 and PL48–PL53). The other 1848 procedures stay in force.
- Án lệ 82/2025/AL: `precedents/anle_82_2025.txt` is the official published text (anle.toaan.gov.vn, TAND373133), not the source GĐT decision.
