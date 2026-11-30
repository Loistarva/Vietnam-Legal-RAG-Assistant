"""Compare auto-deduplicated drops with the kept doc (title/date). Run from staging dir."""
import csv
import pyarrow as pa
import pyarrow.dataset as ds

IN = "D:/AI_PRJ/corpus_crawl_2026-11-29"
drops = [r for r in csv.DictReader(open("drops.csv", encoding="utf-8-sig"))
         if r["reason"].startswith("duplicate_of:") and "(" not in r["reason"]
         and r["doc"] not in ("tvpl:44998", "tvpl:42958", "tvpl:52179", "tvpl:47514", "tvpl:178624")]
man = {r["doc_key"]: r for r in csv.DictReader(open("manifest.csv", encoding="utf-8-sig"))}
vb_ids = [r["doc"].split(":")[1] for r in drops if r["doc"].startswith("vbpl:")]
tv_ids = [int(r["doc"].split(":")[1]) for r in drops if r["doc"].startswith("tvpl:")]
vb = {r["id"]: r for r in ds.dataset(f"{IN}/hf_th1nhng0/data/metadata.parquet").to_table(
    columns=["id", "so_ky_hieu", "title", "ngay_ban_hanh"], filter=ds.field("id").isin(pa.array(vb_ids))).to_pylist()}
tv = {r["id"]: r for r in ds.dataset(f"{IN}/hf_nhn309261/metadata/data-00000-of-00001.parquet").to_table(
    columns=["id", "document_number", "title", "issuance_date"],
    filter=ds.field("id").isin(pa.array(tv_ids, pa.int64()))).to_pylist()}
same = diff = 0
for r in drops:
    src, i = r["doc"].split(":")
    k = r["reason"].split(":", 1)[1]
    kept = man.get(k, {})
    if src == "vbpl":
        m = vb.get(i, {}); num, title, day = m.get("so_ky_hieu"), m.get("title"), m.get("ngay_ban_hanh")
    else:
        m = tv.get(int(i), {}); num, title, day = m.get("document_number"), m.get("title"), m.get("issuance_date")
    ok = day == kept.get("ngay_ban_hanh")
    same += ok
    diff += not ok
    print("SAME" if ok else "DIFF", r["doc"].ljust(13), (num or "")[:18].ljust(18), (day or "").ljust(10), (title or "")[:62],
          "|| kept", k[:18], kept.get("ngay_ban_hanh", ""), kept.get("title", "")[:45])
print("same date", same, "different", diff)
