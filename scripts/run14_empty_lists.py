"""Look up actual reference lists for unresolved CP15 parents and retain receipt-level attribution."""
import argparse
from collections import Counter
from functools import lru_cache
import re
import subprocess

from run11_reference_inventory import literal_project
from run11_source_limits import private_directory
from run12_reference_search import deferred
from run14_recursive import CP, RUN, STATE, query
from search_run11_bibliography import OA, OUT, ROOT, SCOPE, TEMP, digest, owners_input, read, stamp, write

BASE = TEMP / "reports"
INVENTORY = BASE / (RUN + "-empty-inventory.json")
PARTS = BASE / (RUN + "-empty-reviews")
OLD = BASE / "RUN-0013-gap-reviewed.json"
RECENT = BASE / "RUN-0013-reference-accounting.json"


@lru_cache(maxsize=48)
def saved(path):
    return read(path)


def inventory():
    if INVENTORY.exists():
        return
    old = read(OLD)["items"]
    recent = read(RECENT)["no_visible_positions"]
    origins = [(r, r["prior_batch"]) for r in old] + [(r, r["source_batch"]) for r in recent]
    state = read(STATE)
    if len({r["work_id"] for r, _ in origins}) != len(origins) or len(origins) != state["inherited_empty_bibliographies"]:
        raise ValueError("Reconcile the inherited empty-list denominator")
    old_inventory = BASE / "RUN-0013-gap-inventory.json"
    prior_frontier = ROOT / read(TEMP / "runs/RUN-0013.json")["source_frontier"]
    owners = {r["work_id"]: r for p, key in ((old_inventory, "items"), (prior_frontier, "worklist"))
              for r in read(p)[key]}
    hashes = {}
    def bind(path, expected=None):
        name = path.relative_to(ROOT).as_posix()
        if name not in hashes:
            hashes[name] = digest(path)
        if expected and hashes[name] != expected:
            raise ValueError("Changed historical source: " + name)
    for p in (OLD, RECENT, old_inventory, prior_frontier):
        bind(p)
    # Check successful historical endpoint observations before making any network request.
    result = subprocess.run(["rg", "-l", "--no-heading", r'"endpoint_or_url"\s*:\s*"https://api\.openalex\.org/works/W\d+/references"',
                             "temp/query-results"], cwd=ROOT, capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr)
    cached = {}
    for name in result.stdout.splitlines():
        path = ROOT / name
        q = read(path)
        if q["status"] == "success" and q.get("page_complete"):
            cached[q["endpoint_or_url"]] = path
    items = []
    for old_row, batch in origins:
        wid = old_row["work_id"]
        owner = owners[wid]
        batch_path = ROOT / batch
        bind(batch_path)
        source = saved(batch_path)
        row, = [r for r in source["worklist"] if r["work_id"] == wid]
        if any(s["rows"] for s in row["sources"]) or (row.get("literal") or {}).get("rows"):
            raise ValueError("Unexpected positive historical reference evidence")
        links = set()
        candidates = {}
        for s in row["sources"]:
            if not s.get("query_id"):
                continue
            path = OUT / (s["query_id"] + ".json")
            bind(path, source["input_receipts"][path.relative_to(ROOT).as_posix()])
            links.add(path.stem)
            if s["source_id"] == "openalex" and s.get("available") and s["source_reconciled"]:
                for actual in saved(path).get("records", []):
                    if actual.get("work_id") == wid and re.fullmatch(r"W\d+", actual["source_identifier"]):
                        candidates[actual["source_identifier"]] = actual["parent_title"]
        for observation in old_row.get("source_evidence", []):
            if observation["source_id"] != "openalex":
                continue
            path = OUT / (observation["query_id"] + ".json")
            bind(path)
            for actual in saved(path).get("records", []):
                if actual.get("work_id") == wid and re.fullmatch(r"W\d+", actual["source_identifier"]):
                    candidates[actual["source_identifier"]] = actual["parent_title"]
                    links.add(path.stem)
        identity = next(iter(candidates)) if len(candidates) == 1 else None
        url = OA + "/" + identity + "/references" if identity else None
        reuse = cached.get(url)
        if reuse:
            bind(reuse)
        items.append(dict(work_id=wid, work_key=owner["work_key"], task_id=owner["task_id"],
                          doi=owner.get("doi"), epmc=owner.get("epmc"), matched_openalex=identity,
                          matched_parent_titles=candidates, historical_queries=sorted(links), source_batch=batch,
                          previous_literal_query=reuse.stem if reuse else None))
    write(INVENTORY, dict(run_id=RUN, checkpoint_id=CP, scope_id=SCOPE, created_at_utc=stamp(),
                          input_receipts=hashes, items=items))
    print("Inherited gaps", len(items), "unique OpenAlex routes", sum(bool(r["matched_openalex"]) for r in items),
          "already queried", sum(bool(r["previous_literal_query"]) for r in items), flush=True)


def review(start, width):
    inv = read(INVENTORY)
    group = inv["items"][start:start+width]
    PARTS.mkdir(exist_ok=True)
    path = PARTS / f"{start+1:04}-{start+len(group):04}.json"
    if path.exists():
        if not all(digest(ROOT / p) == h for p, h in read(path)["input_receipts"].items()):
            raise ValueError("A saved review input changed")
        return
    results = []
    bindings = {INVENTORY.relative_to(ROOT).as_posix(): digest(INVENTORY)}
    for o in group:
        ident = o["matched_openalex"]
        q = None
        state = "no_unique_matched_openalex_record"
        if ident:
            if o["previous_literal_query"]:
                q = read(OUT / (o["previous_literal_query"] + ".json"))
                mode = "reused"
            elif deferred("openalex", private_directory(RUN)):
                state = "provider_deferred"
            else:
                q = query("GAP-LIST-" + ident, "openalex", OA + "/" + ident + "/references", {}, owners_input([o]),
                          "Inspect this identity-matched parent's individual bibliography, previously missing from the index.",
                          literal_project)
                mode = "queried"
            if q:
                if q["endpoint_or_url"] != OA + "/" + ident + "/references":
                    raise ValueError("Wrong parent reference endpoint")
                p = OUT / (q["query_id"] + ".json")
                bindings[p.relative_to(ROOT).as_posix()] = digest(p)
                success = q["status"] == "success" and q.get("page_complete")
                state = ("visible_positions_require_attribution" if q.get("returned_count") else "source_returned_empty") if success else "source_unavailable"
        results.append(dict(work_id=o["work_id"], work_key=o["work_key"], task_id=o["task_id"], observation=state,
                            query_id=q["query_id"] if q else None, acquisition=mode if q else None,
                            observed_positions=q.get("returned_count") if q and q["status"] == "success" else None,
                            original_bibliography_complete=False))
    write(path, dict(run_id=RUN, checkpoint_id=CP, scope_id=SCOPE, checked_at_utc=stamp(),
                     input_receipts=bindings, items=results, counts=dict(Counter(r["observation"] for r in results))))
    print(path.name, dict(Counter(r["observation"] for r in results)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inventory", "review"))
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--width", type=int, default=20)
    args = parser.parse_args()
    if args.action == "inventory":
        inventory()
    else:
        review(args.start, args.width)
