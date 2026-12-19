#!/usr/bin/env python3
"""Post hoc (29 Nov 2026). Copy the fields that the duplicate-frequency analyses of
Exp65 fix1, Exp66 fix1 and Exp67 read from their result archives into one small
gzip JSON-lines file per archive. The archives are only read; nothing in them changes.

Kept per row: identity, eligibility flags, the candidate order, the theorem-start flag,
and for the initial state and every branch the text key, the structure key and the
goal count under the strict and the lenient success rule. The keys are the SHA-256
values already stored in the rows. Frame files (roots.json, inputs and candidates
JSON lines) are copied as text.

Usage: python3 reduce_rows_posthoc.py ARCHIVE PREFIX OUT.jsonl.gz [MEMBER_FILTER]
"""
import gzip, hashlib, json, sys, zipfile

def end(e):
    if not e:
        return None
    return {"key_text": e["key_text"], "key_struct": e["key_struct"], "goal_count": e["goal_count"]}

def branch(b):
    return {"tactic": b["tactic"], "strict_success": b["strict_success"],
            "strict": {"endpoint": end((b.get("strict") or {}).get("endpoint"))},
            "lenient": {"executable": (b.get("lenient") or {}).get("executable"),
                        "endpoint": end((b.get("lenient") or {}).get("endpoint"))},
            "source": b.get("source")}

def row(r):
    out = {k: r.get(k) for k in ("theorem_id", "root_id", "worker_ok", "strict_evaluable",
                                  "env_before_available", "candidate_order")}
    out["position"] = {"theoremStart": (r.get("position") or {}).get("theoremStart")}
    out["initial_endpoint"] = end(r.get("initial_endpoint"))
    out["branches"] = [branch(b) for b in r.get("branches", [])]
    return out

def main():
    archive, prefix, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    filt = sys.argv[4] if len(sys.argv) > 4 else ""
    h = hashlib.sha256()
    with open(archive, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    archive_sha = h.hexdigest()
    n_rows = n_text = 0
    with zipfile.ZipFile(archive) as z, gzip.open(out_path, "wt", encoding="utf-8") as out:
        out.write(json.dumps({"archive": archive.split("/")[-1], "archive_sha256": archive_sha,
                              "prefix": prefix}) + "\n")
        for name in z.namelist():
            if not name.startswith(prefix) or filt not in name:
                continue
            rel = name[len(prefix):]
            if rel in ("frame/roots.json", "frozen/protocol.json") or (
                    rel.startswith(("inputs/", "candidates/")) and rel.endswith(".jsonl")):
                out.write(json.dumps({"name": rel, "text": z.read(name).decode("utf-8")}) + "\n")
                n_text += 1
            elif rel.startswith("execution/rows/") and rel.endswith(".json") and not rel.endswith(".request.json"):
                out.write(json.dumps({"name": rel, "row": row(json.loads(z.read(name).decode("utf-8")))}) + "\n")
                n_rows += 1
    print(json.dumps({"out": out_path.split("/")[-1], "rows": n_rows, "text_files": n_text,
                      "archive_sha256": archive_sha}))

if __name__ == "__main__":
    main()
