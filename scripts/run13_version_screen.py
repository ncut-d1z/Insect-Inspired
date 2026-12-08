"""Screen unresolved CP14 cross-date tickets against their registered bibliography positions."""
from collections import Counter, defaultdict
from pathlib import Path
import re
from run12_version_screen import EXACT, FAMILY
from run10_reference_records import doi
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical

RUN = "RUN-0013"
CP = "CP-0015"
SCREEN = TEMP / "reports/RUN-0013-version-screen.json"
OLD = TEMP / "reports/RUN-0012-version-screen.json"
DECISIONS = TEMP / "reports/RUN-0012-version-decisions.json"
CACHED = TEMP / "reports/RUN-0012-cached-version-reviews.json"
PARENT = TEMP / "snapshots/checkpoints/CP-0014.json"


def screen():
    if SCREEN.exists():
        return
    input_files = {p.relative_to(ROOT).as_posix(): digest(p) for p in (PARENT, OLD, DECISIONS, CACHED)}
    wanted = {}
    for row in iter_logical("tasks.jsonl"):
        if row["task_id"].startswith("T-R12-CITED-"):
            wanted[row["task_id"]] = row
    if len(wanted) != 582 or any(t["task_state"] == "verified_complete" for t in wanted.values()):
        raise ValueError("Reconcile frozen CP14 ticket membership")
    occurrences = defaultdict(list)
    for tid, task in wanted.items():
        for key in set(task["supporting_record_ids"]):
            if key.startswith("R-"):
                occurrences[key].append(tid)
    listings = defaultdict(list)
    work_ids = set()
    for row in iter_logical("reference-occurrences.jsonl"):
        rid = row["occurrence_id"]
        if rid not in occurrences:
            continue
        text = row["raw_reference"]
        source = row["source"]
        for tid in occurrences[rid]:
            listings[tid].append(dict(occurrence_id=rid, citing_work_id=row["citing_work_id"], cited_work_id=row["cited_work_id"],
                source_id=source["source_id"], locator=row["section"], reference_sha256=row["raw_fingerprint"],
                source_queries=[l["evidence_note"] for l in source["evidence_locator"] if l.get("evidence_note")],
                family_identifiers=sorted({x.lower() for x in FAMILY.findall(text)}),
                revision_strings=sorted({x.lower() for x in EXACT.findall(text)}),
                editorial_stage=bool(re.search(r"\b(in press|forthcoming|in preparation|in revision|to appear)\b", text, re.I))))
        work_ids.update((row["citing_work_id"],row["cited_work_id"]))
    works = {w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in work_ids}
    items = []
    for tid, locs in sorted(listings.items()):
        pair, = {(r["citing_work_id"],r["cited_work_id"]) for r in locs}
        a,b = (works[k] for k in pair)
        item = dict(task_id=tid, citing_work_id=pair[0], cited_work_id=pair[1], citing_doi=a["doi"], citing_date=a["publication_date"],
            cited_doi=b["doi"], cited_date=b["publication_date"], citing_key=a["work_key"], cited_key=b["work_key"], occurrences=locs)
        item["screening"] = ("revision_string" if any(x["revision_strings"] for x in locs) else
            "preprint_family" if any(x["family_identifiers"] for x in locs) else
            "editorial_stage" if any(x["editorial_stage"] for x in locs) else "no_revision_mark")
        items.append(item)
    if len(items)!=len(wanted):
        raise ValueError("Missing frozen occurrence")
    old = read(OLD)
    prior_ids = {r["task_id"] for p in (DECISIONS,CACHED) for r in read(p)["items"]}
    inherited_family = [r for r in old["items"] if r["task_id"] not in prior_ids and any(o["family_identifiers"] for o in r["occurrences"])]
    result = dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,created_at_utc=stamp(),input_receipts=input_files,
        screening_counts=dict(Counter(x["screening"] for x in items)),items=items,
        previously_unreviewed_family_cases=inherited_family,manual_items=0,confirmed_versions=0)
    write(SCREEN,result)
    print(result["screening_counts"],"prior unreviewed preprint cases",len(inherited_family),flush=True)


if __name__ == "__main__":
    screen()
