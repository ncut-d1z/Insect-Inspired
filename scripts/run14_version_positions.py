"""Reconcile every inherited open version ticket with its CP15 occurrences and bibliographic receipts."""
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import re

from escalate_unknown_run7 import parts_for
from history_run10 import blobs
from run12_version_screen import EXACT, FAMILY, OLD
from run14_recursive import CP, RUN, STATE
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write

REPORT = TEMP / "reports" / (RUN + "-version-positions.json")
EVENTS = TEMP / "reports" / (RUN + "-version-position-events.json")


def select(dataset, include):
    revision = read(STATE)["start_commit_sha"]
    with blobs(ROOT) as get:
        manifest = json.loads(get(revision, "temp/partitions/manifest.json"))
        for part in parts_for(dataset, manifest):
            name = "temp/" + part["path"]
            path = ROOT / name
            raw = path.read_bytes() if path.is_file() and part.get("sha256") else None
            if raw is None or hashlib.sha256(raw).hexdigest() != part["sha256"]:
                raw = get(revision, name)
            if part.get("sha256") and hashlib.sha256(raw).hexdigest() != part["sha256"]:
                raise ValueError("Changed CP15 partition " + name)
            for line in raw.splitlines():
                if include(line):
                    yield json.loads(line)


def indexed_first(field, values):
    pattern = re.compile(rb'^\s*\{\s*"' + field.encode() + rb'"\s*:\s*"([^"\\]+)"')
    keys = {v.encode() for v in values}
    def match(line):
        m = pattern.match(line)
        return m[1] in keys if m else json.loads(line)[field] in values
    return match


def main():
    state = read(STATE)
    older = {r["task_id"]: r for r in read(OLD)["items"]}
    wanted = {}
    for t in select("tasks", lambda b: b"-CITED-" in b[:120] or b"T-BIB-CITED-VERSION-" in b[:120]):
        if t["task_id"] in older or re.fullmatch(r"T-R(?:10|11|12|13)-CITED-[\da-f]+", t["task_id"]):
            wanted[t["task_id"]] = t
    active = {k: v for k, v in wanted.items() if v["task_state"] not in ("verified_complete", "not_applicable")}
    if len(active) != state["inherited_version_questions"]:
        raise ValueError("CP15 version membership differs: " + str(Counter((k.split("-")[1], t["task_state"]) for k,t in wanted.items())))
    references = defaultdict(set)
    for tid, t in active.items():
        for rid in {*t["supporting_record_ids"], *older.get(tid, {}).get("occurrence_ids", [])}:
            if rid.startswith("R-"):
                references[rid].add(tid)
    records = defaultdict(list)
    hashes = {OLD.relative_to(ROOT).as_posix(): digest(OLD)}
    @lru_cache(maxsize=20)
    def receipt(qid):
        p = OUT / (qid + ".json")
        hashes[p.relative_to(ROOT).as_posix()] = digest(p)
        return read(p)
    for o in select("reference-occurrences", indexed_first("occurrence_id", references)):
        rid = o["occurrence_id"]
        literal = o["raw_reference"]
        fingerprint = hashlib.sha256(literal.encode()).hexdigest()
        if fingerprint != o["raw_fingerprint"]:
            raise ValueError("Changed reference text " + rid)
        locators = o["source"]["evidence_locator"]
        binds = []
        for loc in locators:
            qid = loc.get("evidence_note") or ""
            if not re.fullmatch(r"Q-[\w.-]+", qid) or not (OUT / (qid + ".json")).exists():
                continue
            q = receipt(qid)
            bound = False
            number = re.search(r",\s*(\d+)$", o["section"] or "")
            if q["source_id"] == "crossref" and number and q["status"] == "success":
                position = int(number[1])
                parents = [r for r in q.get("records", []) if str(r.get("DOI") or "").lower() == str(loc.get("identifier") or "").lower()]
                if len(parents) == 1 and 0 < position <= len(parents[0].get("reference", [])):
                    entry = parents[0]["reference"][position-1]
                    text = entry.get("unstructured") or json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
                    bound = hashlib.sha256(text.encode()).hexdigest() == fingerprint
            binds.append(dict(query_id=qid, publisher_position_sha256_matches=bound))
        obs = dict(occurrence_id=rid, citing_work_id=o["citing_work_id"], cited_work_id=o["cited_work_id"],
                   source_id=o["source"]["source_id"], section=o["section"], reference_sha256=fingerprint,
                   source_bindings=binds, explicit_revision_strings=sorted(set(x.lower() for x in EXACT.findall(literal))),
                   preprint_families=sorted(set(x.lower() for x in FAMILY.findall(literal))),
                   editorial_terms=sorted(set(x.lower() for x in re.findall(r"\b(in press|forthcoming|in preparation|in revision|to appear)\b",literal,re.I))))
        for tid in references[rid]:
            records[tid].append(obs)
    items = []
    for tid, t in sorted(active.items()):
        obs = records[tid]
        prev = older.get(tid, {})
        if not obs and not prev.get("deposit_query"):
            raise ValueError("Missing position or historical deposit for " + tid)
        if prev.get("deposit_query"):
            receipt(prev["deposit_query"])
        if any(o["explicit_revision_strings"] for o in obs):
            label = "printed_revision_candidate"
        elif any(o["preprint_families"] for o in obs):
            label = "unversioned_preprint_family"
        elif any(o["editorial_terms"] for o in obs):
            label = "editorial_stage_only"
        else:
            label = "no_explicit_revision_in_checked_occurrence"
        items.append(dict(task_id=tid, prior_event=t["event_sequence"],
                          cp15_task_state=t["task_state"], occurrence_evidence=obs,
                          historical_deposit_query=prev.get("deposit_query"), screen=label,
                          version_status="awaiting_specific_manifestation"))
    counts = Counter(x["screen"] for x in items)
    positions = {o["occurrence_id"]: o for row in items for o in row["occurrence_evidence"]}
    if REPORT.exists():
        previous=read(REPORT)
        if previous["input_receipts"]!=hashes or len(items)!=len(previous["items"]):
            raise ValueError("Original version screen inputs or membership changed")
        for old,fresh in zip(previous["items"],items,strict=True):
            if {k:v for k,v in old.items() if k!="prior_event"} != {k:v for k,v in fresh.items() if k!="prior_event"}:
                raise ValueError("Original screened occurrence changed: "+old["task_id"])
        write(EVENTS,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,checked_at_utc=stamp(),
                          input_receipts={REPORT.relative_to(ROOT).as_posix():digest(REPORT)},
                          event_sequence_at_cp15={i["task_id"]:i["prior_event"] for i in items}))
        print("Bound original, immutable version-screen rows to CP15 event sequences",len(items),flush=True)
        return
    write(REPORT, dict(run_id=RUN, checkpoint_id=CP, scope_id=SCOPE, screened_at_utc=stamp(),
                       cp15_commit=state["start_commit_sha"], input_receipts=hashes, items=items,
                       counts=dict(ticket_count=len(items), distinct_occurrences=len(positions),
                                   publisher_deposit_matches=sum(any(b["publisher_position_sha256_matches"] for b in o["source_bindings"]) for o in positions.values()),
                                   screening=dict(counts), confirmed_by_screen=0, manual_reviews=0)))
    print(read(REPORT)["counts"], flush=True)


if __name__ == "__main__":
    main()
