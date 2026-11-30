"""Fetch tapchitoaan.vn precedent pages politely and extract the post body."""
import hashlib
import html
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

D = Path("D:/AI_PRJ/corpus_crawl_2026-11-29/anle_raw")
P = D / "pages"
P.mkdir(exist_ok=True)
links = [x.strip() for x in (D / "all_links.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
out = []
for slug in links:
    f = P / (hashlib.md5(slug.encode()).hexdigest()[:10] + ".html")
    if not f.exists() or f.stat().st_size < 1000:
        url = "https://tapchitoaan.vn/" + urllib.parse.quote(slug, safe="-./")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            f.write_bytes(urllib.request.urlopen(req, timeout=30).read())
        except Exception as e:  # noqa: BLE001
            print("ERR", slug[:60], e)
            continue
        time.sleep(1)
    t = f.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r'class="single-post-content"(.*?)(<footer|class="footer-content")', t, re.S)
    body = m.group(1) if m else ""
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", body, flags=re.S)
    body = re.sub(r"</(p|div|h\d|li|tr)>|<br\s*/?>", "\n", body)
    body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    body = "\n".join(" ".join(x.split()) for x in body.splitlines() if x.strip())
    body = unicodedata.normalize("NFC", body)
    num = re.search(r"Án lệ số\s*(\d+)\s*/\s*(\d{4})\s*/\s*AL", body)
    k = re.search(r"Khái quát nội dung của án lệ:?\s*(.{0,700})", body, re.S)
    out.append({"slug": slug, "file": f.name, "number": f"{int(num.group(1)):02d}/{num.group(2)}/AL" if num else None,
                "chars": len(body), "summary": (k.group(1) if k else "").replace("\n", " ")[:700], "body": body})
seen = {}
for o in out:
    key = o["number"] or o["slug"]
    if key not in seen or o["chars"] > seen[key]["chars"]:
        seen[key] = o
json.dump(list(seen.values()), open(D / "anle_pages.json", "w", encoding="utf-8"), ensure_ascii=False)
print("pages", len(out), "unique", len(seen), "with number", sum(1 for o in seen.values() if o["number"]))
