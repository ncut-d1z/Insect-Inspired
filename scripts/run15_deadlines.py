"""Stage the launch-time 24-hour escalations without holding the whole Work ledger in memory."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess

from checkpoint_cp10 import TERMINAL
from escalate_unknown_run7 import CAP, encoded, next_event, objects_with_paths, replace_status_tokens
from search_run11_bibliography import ROOT, TEMP, read, stamp
from run15_frontier import RUN, CP, STATE

MANIFEST = "temp/partitions/manifest.json"
INVENTORY = "temp/reports/RUN-0015-deadlines-start.json"
REPORT = "temp/reports/RUN-0015-deadlines-applied.json"
REVIEW_ID = re.compile(rb'"review_task_id"\s*:\s*"([^"\\]+)"')


# CP15 logged these two bibliographic fields on their own tasks. Neither uses a
# separate status-bearing field object in a Work or reference occurrence.
STANDALONE_FIELDS = {
    "T-R13-IDENT-STINKBUGS-11": "reference_occurrences.R-R13-8c062db60c5a90e726a9.cited_work_id",
    "T-R13-PAGINATION-f500b6b06b84db52d671": "pages.end",
}


def hash_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def checked_part(part):
    raw = (TEMP / part["path"]).read_bytes()
    if hash_bytes(raw) != part["sha256"] or len(raw) != part["bytes"]:
        raise ValueError("Input partition differs " + part["path"])
    return raw


def put(stage, rel, data):
    path = stage / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def put_json(stage, rel, obj):
    put(stage, rel, (json.dumps(obj, ensure_ascii=False, separators=(",",":"))+"\n").encode())


def input_targets(cache):
    inventory = read(ROOT / INVENTORY)
    state = read(STATE)
    if state["started_at_utc"] != inventory["evaluated_at_utc"]:
        raise ValueError("Launch clock differs")
    if cache:
        targets = read(cache)["todo"]
    else:
        from history_run10 import blobs
        from escalate_unknown_run7 import parts_for
        clocks = {}
        with blobs(ROOT) as get:
            base = state["start_commit_sha"]
            manifest = json.loads(get(base, MANIFEST))
            for part in parts_for("tasks", manifest):
                data = get(base,"temp/"+part["path"])
                if hash_bytes(data) != part["sha256"]:
                    raise ValueError("Sealed task part differs")
                for line in data.splitlines():
                    t = json.loads(line)
                    if t.get("unknown_since_utc"):
                        clocks[t["task_id"]] = (t["unknown_since_utc"],t["deadline_at_utc"],t["task_state"],
                            t.get("overdue") is True and t["priority"] in ("high","critical"),t["event_sequence"])
        start = datetime.fromisoformat(state["started_at_utc"])
        targets = {key:r for key,r in clocks.items() if r[2] not in TERMINAL and not r[3] and datetime.fromisoformat(r[1]) <= start}
    h = hashlib.sha256()
    for tid,r in sorted(targets.items()):
        h.update((json.dumps([tid,r[0],r[1],r[4]],separators=(",",":"))+"\n").encode())
    if h.hexdigest() != inventory["pending_set_sha256"] or len(targets) != inventory["first_escalations_due"]:
        raise ValueError("Due worklist differs from the startup snapshot")
    return targets,inventory


class Dataset:
    def __init__(self, stage, name):
        self.stage, self.name = stage, name
        self.hash = hashlib.sha256()
        self.parts = []
        self.count = 0

    def emit(self, raw, records, old=None):
        if not raw:
            return
        h = hash_bytes(raw)
        rel = self.name if not self.parts else "partitions/"+self.name[:-6]+"/"+h+".jsonl"
        if not old or old["path"] != rel or old["sha256"] != h:
            path = TEMP / rel
            if not path.is_file() or hash_bytes(path.read_bytes()) != h:
                put(self.stage, "temp/"+rel, raw)
        self.parts.append(dict(path=rel, bytes=len(raw), records=records, sha256=h))
        self.hash.update(raw)
        self.count += records

    def entry(self):
        return dict(logical_records=self.count, logical_sha256=self.hash.hexdigest(),parts=self.parts)


def stage_maintenance(stage, cache, *, evidence=None, inventory_path=INVENTORY, report_path=REPORT):
    if stage.exists() and any(stage.iterdir()):
        raise ValueError("Use a fresh output directory so failed-pass chunks cannot enter the publication inventory")
    targets, startup = evidence if evidence is not None else input_targets(cache)
    evaluated = stamp()
    current_manifest = (ROOT/MANIFEST).read_bytes()
    manifest = json.loads(current_manifest)
    records = manifest["datasets"]
    task_parts = records["tasks.jsonl"]["parts"]
    observed = {}
    for part in task_parts:
        for line in checked_part(part).splitlines():
            if b'"unknown_since_utc"' not in line:
                continue
            t = json.loads(line)
            tid = t["task_id"]
            if tid in targets:
                if [t.get("unknown_since_utc"),t.get("deadline_at_utc")] != list(targets[tid][:2]):
                    raise ValueError("An original task clock changed "+tid)
                observed[tid] = (t["event_sequence"],t["task_state"],t.get("overdue") is True and t["priority"] in ("high","critical"))
    if targets.keys() != observed.keys():
        raise ValueError("A startup task went missing")
    due = {tid for tid,(seq,state,high) in observed.items() if state not in TERMINAL and not high}
    wanted = {tid.encode() for tid in due}
    transitions = Counter()
    counts = Counter()
    changed_parts = []
    linked = set()
    names = sorted(set(records) | {p.name for p in TEMP.glob("*.jsonl")})
    for name in names:
        if name=="tasks.jsonl":
            continue
        prior=records.get(name)
        if prior:
            parts=prior["parts"]
        else:
            p=TEMP/name
            if not p.is_file() or not p.stat().st_size:
                continue
            b=p.read_bytes();parts=[dict(path=name,bytes=len(b),sha256=hash_bytes(b),records=b.count(b"\n"))]
        ds=Dataset(stage,name)
        changed_before = len(changed_parts)
        for part in parts:
            raw=checked_part(part)
            if b'"unknown"' not in raw or b'"review_task_id"' not in raw:
                ds.emit(raw,part["records"],old=part); continue
            data=bytearray(); n=0; change=0; fields=0; before=len(ds.parts)
            for line in raw.splitlines(keepends=True):
                if b'"unknown"' in line and (any(m[1] in wanted for m in REVIEW_ID.finditer(line)) or b'\\u' in line):
                    obj=json.loads(line); leaves=[]
                    for ptr,field in objects_with_paths(obj):
                        tid=field.get("review_task_id")
                        if field.get("status")=="unknown" and tid in due:
                            if field.get("unknown_since_utc")!=targets[tid][0]:
                                raise ValueError("Linked field clock changed "+tid)
                            leaves.append((ptr+"/status",field,tid))
                    if leaves:
                        standard=encoded(obj)==line
                        if not standard:
                            line=replace_status_tokens(line,[p for p,_,_ in leaves])
                        for ptr,field,tid in leaves:
                            field["status"]="unknown_review_required";linked.add(tid)
                        if standard:
                            line=encoded(obj)
                        elif json.loads(line)!=obj:
                            raise ValueError("Changed an unrelated field")
                        change+=1;fields+=len(leaves)
                if data and len(data)+len(line)>CAP:
                    ds.emit(bytes(data),n,old=part);data=bytearray();n=0
                data.extend(line);n+=1
            ds.emit(bytes(data),n,old=part)
            if change:
                changed_parts.append(dict(dataset=name,before_part=part["path"],before_sha256=part["sha256"],
                    after_parts=[s["path"] for s in ds.parts[before:]],changed_records=change,field_transitions=fields))
                transitions[name]+=fields;counts[name]+=change
        if len(changed_parts)!=changed_before and (prior or len(ds.parts)>1):
            records[name]=ds.entry()
    # Source task rows are retained byte for byte. Each due, open task receives one new event.
    ds=Dataset(stage,"tasks.jsonl")
    for part in task_parts[:-1]:
        ds.emit(checked_part(part),part["records"],old=part)
    last=task_parts[-1];data=bytearray(checked_part(last));n=last["records"]
    event_count=0;seen=set();standalone={};old_event_hash=hashlib.sha256();new_event_hash=hashlib.sha256()
    for part in task_parts:
        for line in checked_part(part).splitlines(keepends=True):
            if b'"unknown_since_utc"' not in line:continue
            t=json.loads(line);tid=t["task_id"]
            if tid not in due or t["event_sequence"]!=observed[tid][0]:continue
            if tid in seen:raise ValueError("Duplicate current task "+tid)
            seen.add(tid)
            if tid in STANDALONE_FIELDS and t.get("field_path")==STANDALONE_FIELDS[tid] and t.get("review_task_id")==tid:
                standalone[tid]=t["field_path"]
            event=next_event(t,evaluated);event["checkpoint_id"]=CP
            if not(event["unknown_since_utc"]==t["unknown_since_utc"] and event["deadline_at_utc"]==t["deadline_at_utc"]
                   and event["event_sequence"]==t["event_sequence"]+1 and event["overdue"] and event["priority"] in ("high","critical")):
                raise ValueError("Escalation violates task invariants "+tid)
            added=encoded(event);old_event_hash.update(line);new_event_hash.update(added)
            if data and len(data)+len(added)>CAP:
                ds.emit(bytes(data),n,old=last);data=bytearray();n=0
            data.extend(added);n+=1;event_count+=1
    if seen!=due or due-linked!=set(standalone) or not linked<=due:
        raise ValueError(f"Different active task and field sets: tasks={len(due)} events={len(seen)} fields={len(linked)}, examples={sorted(due-linked)[:3]}")
    ds.emit(bytes(data),n,old=last)
    records["tasks.jsonl"]=ds.entry()
    old_parts={p["path"] for row in json.loads(current_manifest)["datasets"].values() for p in row["parts"]}
    new_parts={p["path"] for row in records.values() for p in row["parts"]}
    removed=sorted("temp/"+p for p in old_parts-new_parts if p.startswith("partitions/"))
    put_json(stage,MANIFEST,manifest)
    report=dict(run_id=RUN,scope_id="SCOPE-0001",target_checkpoint=CP,maintenance_only=True,
       launch_evaluated_at_utc=startup["evaluated_at_utc"],applied_event_timestamp_utc=evaluated,
       startup_inventory=inventory_path,startup_inventory_sha256=hash_bytes((ROOT/inventory_path).read_bytes()),
       startup_due=startup["due_at_launch"],already_escalated_at_launch=startup["already_escalated"],
       first_escalations_due=startup["first_escalations_due"],task_events_appended=event_count,
       corresponding_field_transitions=sum(transitions.values()),unique_field_tasks=len(linked),
       resolved_or_upgraded_since_start=len(targets)-len(due),changed_records_by_dataset=dict(counts),
       fields_by_dataset=dict(transitions),previous_manifest_sha256=hash_bytes(current_manifest),
       result_manifest_sha256=hash_bytes((stage/MANIFEST).read_bytes()),
       original_latest_event_lines_sha256=old_event_hash.hexdigest(),new_event_lines_sha256=new_event_hash.hexdigest(),
       changed_field_parts=changed_parts,retired_partition_files=removed,
       new_works=0,new_edges=0,new_assessments=0,manual_reviews=0,external_requests=0)
    if standalone:report["standalone_bibliographic_field_tasks"]=standalone
    put_json(stage,report_path,report)
    print(event_count,sum(transitions.values()),dict(counts),len(removed),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage",type=Path,required=True)
    p.add_argument("--verified-startup-cache",type=Path)
    args=p.parse_args()
    stage_maintenance(args.stage,args.verified_startup_cache)
