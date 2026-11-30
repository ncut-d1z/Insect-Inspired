"""Count CP12 from the complete partitioned registry, source receipts and latest task events."""
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import sys

from audit_cp10 import REQUEST_COUNT_BASIS
from checkpoint_cp10 import CURSOR_FIELDS, DIMENSIONS, TERMINAL, check_task_successor, objects, require, utc
from escalate_unknown_run7 import logical_lines, logical_names
from partitioned_checkpoint import share_readonly_cursor
from search_run10_references import CP, OUT, ROOT, RUN, SCOPE, TEMP, read


def checkpoint_task_index(rows, frontier_tasks, *, readonly_cursors=False):
    latest, clocks, owners, pool = {}, {}, {}, {}
    for row in rows:
        key = row["task_id"]
        clock = clocks.get(key)
        check_task_successor(row, latest.get(key), clock and clock[0], clock and clock[1])
        if row.get("unknown_since_utc"):
            clocks[key] = (row["unknown_since_utc"], row.get("deadline_at_utc"), row.get("overdue"), row.get("priority"))
        if key in frontier_tasks:
            owners[key] = row.get("entity_id")
        state = {field: row.get(field) for field in CURSOR_FIELDS}
        for field in ("task_state", "failure_reason", "review_condition"):
            if isinstance(state[field], str):
                state[field] = sys.intern(state[field])
        latest[key] = share_readonly_cursor(state, pool) if readonly_cursors else state
    return latest, clocks, owners


def collect(frozen, run_id=RUN, *, readonly_cursors=False):
    run = read(TEMP / "runs" / (run_id+".json"))
    use_run11 = run_id == "RUN-0011"
    use_run12 = run_id == "RUN-0012"
    continuing = "source_accounting" in run and "source_frontier" in run
    checkpoint = run.get("target_checkpoint_id") or CP
    parent_file = TEMP / "snapshots/checkpoints" / (run.get("recovered_checkpoint_id",run["start_checkpoint_id"])+".json")
    parent = {k:v for k,v in read(parent_file).items() if k in {"counts","coverage"}}
    number = str(int(run_id.rsplit("-",1)[1]))
    run_prefix = "run"+number+"_"
    scope = read(TEMP / "snapshots/scope.json")
    manifest = read(TEMP / "partitions/manifest.json")
    now = datetime.fromisoformat(frozen)
    def rows(name):
        return (json.loads(line) for line in logical_lines(ROOT, name, manifest))

    totals = {}
    fields = Counter()
    for name in logical_names(ROOT, manifest):
        totals[name] = 0
        for raw in logical_lines(ROOT, name, manifest):
            totals[name] += 1
            if b'"unknown_since_utc"' in raw and b'"review_task_id"' in raw:
                for value in objects(json.loads(raw)):
                    state = value.get("status")
                    if state in {"unknown", "unknown_review_required"} and value.get("unknown_since_utc") and value.get("review_task_id"):
                        if (now-utc(value["unknown_since_utc"])).total_seconds() >= 86400:
                            require(state == "unknown_review_required", "Overdue unknown field")
                        fields[state] += 1
    index=read(ROOT/run["next_backward_frontier"])
    if index.get("format")=="sha256-bound-breadth-first-slices-v1":
        from run15_resume import materialize_index
        frontier=materialize_index(index,lambda name:(ROOT/name).read_bytes())
    else:frontier=index["worklist"]
    latest, field_clocks, owners = checkpoint_task_index(
        rows("tasks"), {w["task_id"] for w in frontier}, readonly_cursors=readonly_cursors)
    opened = sorted(k for k,v in latest.items() if v["task_state"] not in TERMINAL)
    clocks = {tid:utc(field_clocks[tid][1]) for tid in opened if tid in field_clocks}
    due = {tid for tid,end in clocks.items() if end<=now}
    require(all(field_clocks[k][2] and field_clocks[k][3] in {"high","critical","urgent"} for k in due), "Unprocessed deadline")
    dims = defaultdict(Counter)
    work_ids = set()
    keys = {}
    for w in rows("works"):
        work_ids.add(w["work_id"])
        keys[w["work_id"]]=w["work_key"]
        for k in DIMENSIONS: dims[k][w["dimension_status"][k]] += 1
    active = [a for a in rows("assessments") if a["assessment_status"]=="active"]
    eligible = [a for a in active if a["evidence_admission_status"]=="eligible"]
    themes = {f"L{i:02d}":set() for i in range(1,10)}
    for a in eligible: themes[a["limitation_id"]].add(a["work_id"])
    union=set.union(*themes.values())
    require(union <= work_ids and len(work_ids)==totals["works"], "Work or topic identity mismatch")
    queries=list(rows("queries")); current={q["query_id"]:q for q in queries if q["checkpoint_id"]==checkpoint}
    observations=[o for o in rows("source-observations") if o.get("query_id") in current]
    require(Counter(o["query_id"] for o in observations)==Counter({k:1 for k in current}),"Missing observation")
    require(set(current)=={p.stem for p in OUT.glob("Q-RUN"+number+"-*.json")},"Unregistered request receipt")
    requests=0
    for o in observations:
        path=ROOT/o["receipt_path"];raw=path.read_bytes();receipt=json.loads(raw)
        require(hashlib.sha256(raw).hexdigest()==o["receipt_sha256"] and receipt["query_id"]==o["query_id"] and
                receipt["status"]==o["status"] and receipt["external_request_count"]==o["external_request_count"]==1 and
                o["external_request_count_basis"]==REQUEST_COUNT_BASIS and not o["cache_hit"],"Unbound source receipt")
        requests+=o["external_request_count"]
    reviews=[r for r in rows("manual-reviews") if r["run_id"]==run_id]
    require(len(reviews)==len({r["review_id"] for r in reviews})==run["manual_review_items_used"] and
            all((ROOT/r["artifact"]).is_file() for r in reviews),"Review budget binding")
    require(run["scope_id"]==scope["scope_id"]==SCOPE and run["research_cutoff_at_utc"]==scope["cutoff_at_utc"] and
            requests==run["external_requests_used"]<=run["budget"]["external_requests"] and len(reviews)<=run["budget"]["manual_review_items"] and
            run["paid_spend"]==0 and (now-utc(run["started_at_utc"])).total_seconds()<=3600*run["budget"]["wall_clock_hours"],"Frozen scope or budget mismatch")
    resolved=sum(r["cited_work_id"] is not None for r in rows("reference-occurrences"))
    contexts=sum(bool(e["context_locators"]) and any(role!="unknown" for role in e["citation_roles"]) for e in rows("citation-edges"))
    maint=[read(p) for p in (TEMP/"reports").glob(run_id+"-deadlines-*.json")]
    if run_id=="RUN-0015":
        maintain_paths=[TEMP/"reports"/(run_id+"-deadlines-applied.json"),TEMP/"reports"/(run_id+"-review-clock-applied.json")]
        maint=[dict(task_events=r["task_events_appended"],field_transitions=r["corresponding_field_transitions"])
               for p in maintain_paths if p.exists() for r in [read(p)]]
    count={k:v for k,v in parent["counts"].items() if not (k.startswith("run") and k.partition("_")[0][3:].isdigit())}
    count.update(canonical_works=len(work_ids),versions=totals["versions"],people_records=totals["authors"],organizations=totals["organizations"],projects=totals["projects"],
        reference_occurrences=totals["reference-occurrences"],resolved_occurrences=resolved,unresolved_occurrences=totals["reference-occurrences"]-resolved,
        citation_edges=totals["citation-edges"],context_reviewed_edges=contexts,assessments=len(active),eligible_claims=len(eligible),
        insufficient_claims=sum(a["evidence_admission_status"]=="insufficient_evidence" for a in active),counter_evidence_claims=sum(a["counter_evidence"] for a in active),
        fully_resolved_claims=sum(a["handling_level"]=="fully_resolved" for a in active),topic_work_union=len(union),u00_works=len(work_ids-union),
        task_events=totals["tasks"],unique_tasks=len(latest),unresolved_tasks=len(opened),queries=len(queries),
        exact_query_timestamps=sum(q.get("query_time_status","exact")=="exact" for q in queries),unavailable_exact_query_timestamps=sum(q.get("query_time_status")=="unavailable_exact" for q in queries),
        manual_review_activities=totals["manual-reviews"],unknown_fields=sum(fields.values()),open_unknown_review_tasks=len(clocks),overdue_open_unknown_review_tasks=len(due),
        **{run_prefix+"external_requests":requests,run_prefix+"manual_reviews":len(reviews),run_prefix+"deadline_task_events":sum(m["task_events"] for m in maint),
           run_prefix+"deadline_field_transitions":sum(m["field_transitions"] for m in maint)})
    count.update({k+"_works":len(v) for k,v in themes.items()})
    delta={k:v-parent["counts"][k] for k,v in count.items() if k in parent["counts"]}
    require(delta["eligible_claims"]==delta["assessments"]==delta["context_reviewed_edges"]==0,"Unexpected change to scientific admissions")
    discovered=[w for q in current.values() for w in q["new_work_ids"]]
    require(len(discovered)==len(set(discovered))==delta["canonical_works"] and set(discovered)<=work_ids,"New Work credits differ")
    retired=defaultdict(set)
    for a in rows("aliases"):
        if a.get("historical_key"):retired[a["historical_key"]].add(a["target_id"])
    require(all(not (retired[keys[w]]-{w}) for w in discovered),"New Work occupies another Work's historical key")
    if continuing:
        source_report=read(ROOT/run["source_accounting"])
        original=read(ROOT/run["source_frontier"])["worklist"]
        require(source_report["with_entries"]+source_report["without_entries"]==source_report["visited"]<=len(original) and
                source_report["source_frontier_sha256"]==run["source_frontier_sha256"],"Saved parent source accounting differs")
    elif use_run11:
        source_report=read(TEMP/"reports/RUN-0011-CP12-parent-reconciliation-reconciled.json")
        original=read(ROOT/run["frontier"])["worklist"]
        require(source_report["visited"]==len(original)==2620 and original[0]["work_key"]=="Hildreth1987" and
                source_report["with_entries"]+source_report["without_entries"]==len(original),"CP12 parent queue differs")
        require(source_report["source_frontier_sha256"]==hashlib.sha256((ROOT/run["frontier"]).read_bytes()).hexdigest(),"CP12 frontier changed")
    else:
        first=read(TEMP/"reports/RUN-0010-integration-initial-79.json")["coverage"]
        original=read(TEMP/"reports/RUN-0010-initial-frontier.json")["worklist"]
        require(len(original)==79 and [r["work_id"] for r in original]==[r["work_id"] for r in first],"CP11 parent queue differs")
        source_positions=Counter()
        for r in first:
            for page in r["source_lists"]:source_positions[page["source_id"]]+=page["rows"]
        require(source_positions=={"crossref":4680,"europepmc":4279,"openalex":166} and sum(bool(r["counts"].get("occurrences")) for r in first)==78,"CP11 source coverage differs")
    require(len({w["work_id"] for w in frontier})==len(frontier) and all(owners[w["task_id"]]==w["work_id"] and
            keys[w["work_id"]]==w["work_key"] and latest[w["task_id"]]["task_state"] not in TERMINAL for w in frontier),"Recursive frontier disconnected")
    coverage={k:dict(denominator=len(work_ids),states=dict(v)) for k,v in dims.items()}
    coverage.update(phase_status={**parent["coverage"]["phase_status"],**{f"P{i}":"iterated_partial" for i in range(3,7)}},
        closure=dict(established=False,reason="尚有未检索的递归队列、版本歧义、身份缺口及未核实科学主张。"),
        reconciliation=dict(K=len(work_ids),T_union=len(union),U=len(work_ids-union),T_i={k:len(v) for k,v in themes.items()}),
        scientific_gates=parent["coverage"]["scientific_gates"],unknown_review=dict(field_states=dict(fields),open_tasks=len(clocks),overdue_open_tasks=len(due),
            unupgraded_overdue_tasks=0,next_deadline_utc=min((v.isoformat().replace("+00:00","Z") for v in clocks.values() if v>now),default=None)),
        task_states=dict(Counter(t["task_state"] for t in latest.values())),logical_record_counts=totals,
        **{("delta_from_cp"+str(int(run["start_checkpoint_id"][3:])) if run_id in ("RUN-0013","RUN-0014") else "delta_from_operational_cp16" if run_id=="RUN-0015" else "delta_from_recovered_cp13" if use_run12 else "delta_from_cp12" if use_run11 else "delta_from_cp11"):delta},
        source_requests=dict(by_source=dict(Counter(o["source_id"] for o in observations)),by_status=dict(Counter(o["status"] for o in observations))),
        backward_queue=dict(path=run["next_backward_frontier"],work_count=len(frontier)),
        version_review=read(ROOT/run["version_review_file"] if continuing else TEMP/"reports"/(run_id+"-cited-versions.json"))["counts"],
        abstract_review=read(ROOT/run["abstract_review_file"] if continuing else TEMP/"reports"/(run_id+"-abstract-affiliation-review.json"))["counts"],
        reading_policy={"allowed_materials":run["read_scope"]},synchronization={"status_at_freeze":"pending_post_commit_readback"})
    if use_run11:
        require({w["work_id"] for w in frontier}==set(discovered),"Discovered Work IDs must all have a continuing reference task")
        coverage["parent_reference_search"]={k:source_report[k] for k in ("visited","with_entries","without_entries","positions","original_bibliographies_verified_complete")}
        motion=TEMP/"reports/RUN-0011-motion-abstract-integration.json"
        if motion.exists():
            combined=Counter(coverage["abstract_review"]);combined.update(read(motion)["counts"])
            coverage["abstract_review"]=dict(combined)
    if use_run12:
        scientific=source_report["scientific_reviews"]
        extra=scientific["insect_abstracts"]
        coverage["abstract_review"]={**coverage["abstract_review"],
                "abstracts":coverage["abstract_review"]["abstracts"]+extra["reviewed_abstracts"],
                "insect_odometry_abstracts":extra["reviewed_abstracts"]}
        coverage["cp12_deposited_version_recheck"]=scientific["cp12_xml"]
        coverage["publication_funding_review"]=scientific["publication_funding"]
    if continuing:
        inherited={r["work_id"] for r in original[source_report["visited"]:]}
        require(inherited.isdisjoint(discovered) and {r["work_id"] for r in frontier}==inherited|set(discovered),"Saved frontier lost or duplicated a continuing Work")
        coverage["parent_reference_search"]={k:source_report[k] for k in ("visited","with_entries","without_entries","positions","original_bibliographies_verified_complete")}
        if run_id in ("RUN-0013","RUN-0014","RUN-0015"):
            coverage["version_review"]=source_report["scientific_reviews"]["versions"]
            coverage["abstract_review"]=source_report["scientific_reviews"]["entities_and_abstracts"]
    if not continuing:
        latest = dict(sorted(latest.items()))
    return count,coverage,latest,opened
