import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import survey as s

OUT = os.path.dirname(os.path.abspath(__file__))
corpus = json.load(open(os.path.join(OUT, "corpus.json"), encoding="utf-8"))
rows = []
for entry in corpus:
    text = s.read_pinned(entry["repo"], entry["commit"], entry["path"])
    rows.append({
        "repo": entry["repo"], "path": entry["path"], "stars": entry["stars"],
        "commit": entry["commit"],
        "bullets": s.counts(s.bullet_rules(text)),
        "sentences": s.counts(s.sentence_rules(text)),
    })
    if len(rows) % 40 == 0:
        print("progress", len(rows), flush=True)
json.dump(rows, open(os.path.join(OUT, "rows.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
s.report(rows)
tot = sum(r["bullets"]["rules"] for r in rows)
narrow = sum(r["bullets"]["with_exception"] for r in rows)
extra = sum(r["bullets"]["with_exception_broad"] for r in rows)
print("narrow", narrow, round(narrow / tot, 4), "upper", narrow + extra,
      round((narrow + extra) / tot, 4))
