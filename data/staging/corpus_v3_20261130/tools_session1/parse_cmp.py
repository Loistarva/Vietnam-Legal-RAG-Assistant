"""Compare old vs new parser outputs. usage: parse_cmp.py OLD.py NEW.py OUT.csv DIR [DIR...]"""
import contextlib, csv, hashlib, importlib.util, io, json, sys
from pathlib import Path
def load(p, name):
    spec = importlib.util.spec_from_file_location(name, p); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
old, new = load(sys.argv[1], "p_old"), load(sys.argv[2], "p_new")
def run(mod, text, did):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            arts, foot = mod.parse_text_to_articles(text, did)
        ser = json.dumps([a.model_dump() if hasattr(a, "model_dump") else a for a in arts], ensure_ascii=False, sort_keys=True, default=str)
        return len(arts), sum(len(a.model_dump_json()) if hasattr(a,'model_dump_json') else 0 for a in arts), hashlib.sha1(ser.encode()).hexdigest()[:12], ""
    except Exception as ex:
        return 0, 0, "", f"{type(ex).__name__}: {str(ex)[:120]}"
rows = []
for d in sys.argv[4:]:
    for f in sorted(Path(d).glob("*.txt")):
        t = f.read_text(encoding="utf-8")
        a, b = run(old, t, f.stem), run(new, t, f.stem)
        rows.append({"dir": Path(d).name, "file": f.name, "old_n": a[0], "new_n": b[0], "old_chars": a[1], "new_chars": b[1],
                     "same": a[2] == b[2] and a[3] == b[3], "old_err": a[3], "new_err": b[3]})
with open(sys.argv[3], "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
from collections import Counter
print(Counter((r["dir"], r["same"]) for r in rows))
for r in rows:
    if not r["same"]:
        print(r["dir"], r["file"][:50], r["old_n"], "->", r["new_n"], r["old_chars"], "->", r["new_chars"], "|", r["old_err"][:60], "|", r["new_err"][:60])
