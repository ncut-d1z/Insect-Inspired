"""Independently compare the original Git rows and the startup deadline transaction."""
from collections import Counter
from pathlib import PurePosixPath
from datetime import datetime
import hashlib
import json
from checkpoint_cp10 import TERMINAL
from escalate_unknown_run7 import encoded, next_event, objects_with_paths, parts_for
from history_run11 import CANONICAL, compare, git, part_sequence, require, sha, tree
from search_run11_bibliography import ROOT
from storage import unpack


def verify_maintenance(get, before, commit, name, report, seen):
    before_raw=get(before,"temp/partitions/manifest.json")
    after_raw=get(commit,"temp/partitions/manifest.json")
    require(sha(before_raw)==report["previous_manifest_sha256"] and sha(after_raw)==report["result_manifest_sha256"],"Maintenance manifest mismatch")
    old,new=json.loads(before_raw),json.loads(after_raw)
    lt,rt=tree(before),tree(commit)
    names={k.removesuffix(".jsonl") for k in old["datasets"] if old["datasets"][k]!=new["datasets"].get(k)}
    require(old["datasets"].keys()==new["datasets"].keys() and names=={"tasks",*(x[:-6] for x in report["changed_records_by_dataset"])},"Maintenance changed unexpected ledgers")
    permitted={"temp/partitions/manifest.json"};tally=Counter()
    def sequences(ds):
        l,r=parts_for(ds,old),parts_for(ds,new)
        permitted.update("temp/"+p["path"] for p in [*l,*r])
        return part_sequence(get,before,lt,l,seen),part_sequence(get,commit,rt,r,seen)
    added={};new_hash=hashlib.sha256();old_hash=hashlib.sha256()
    evaluated=report["applied_event_timestamp_utc"];as_of=datetime.fromisoformat(report["launch_evaluated_at_utc"])
    for same,a,b in compare(get,before,commit,*sequences("tasks")):
        if same:tally["byte_identical_row_comparisons"]+=same;continue
        if a is not None:
            require(a==b,"Maintenance changed a historical task event")
            tally["byte_identical_row_comparisons"]+=1;continue
        t=json.loads(b);tid=t["task_id"]
        require(tid not in added and t["overdue"] and t["priority"] in ("high","critical") and t["updated_at_utc"]==evaluated,"Invalid appended priority")
        require(t["checkpoint_id"]==report["target_checkpoint"] and t["task_state"] not in TERMINAL and datetime.fromisoformat(t["deadline_at_utc"])<=as_of,"Non-due priority event")
        added[tid]=(t["event_sequence"],sha(b))
        new_hash.update(b);tally["appended_rows"]+=1
    all_due=set(added);found=set();standalone={}
    from run15_deadlines import STANDALONE_FIELDS
    for part in parts_for("tasks",old):
        for line in unpack(get(before,"temp/"+part["path"]),part).splitlines(keepends=True):
            if b'"unknown_since_utc"' not in line:continue
            t=json.loads(line);tid=t["task_id"]
            if tid not in added:continue
            sequence,digest=added[tid]
            require(t["event_sequence"]<sequence,"Out-of-order priority escalation")
            if t["event_sequence"]+1!=sequence:continue
            require(tid not in found and not (t["overdue"] and t["priority"] in ("high","critical")),"Duplicated escalation")
            desired=next_event(t,evaluated);desired["checkpoint_id"]=report["target_checkpoint"]
            require(sha(encoded(desired))==digest,"Task identity, original clock or unrelated property changed")
            old_hash.update(line);found.add(tid)
            if tid in STANDALONE_FIELDS and t.get("field_path")==STANDALONE_FIELDS[tid] and t.get("review_task_id")==tid:
                standalone[tid]=t["field_path"]
    require(found==all_due and len(added)==report["task_events_appended"] and old_hash.hexdigest()==report["original_latest_event_lines_sha256"] and new_hash.hexdigest()==report["new_event_lines_sha256"],"Priority event signatures differ")
    del found
    changed=Counter();fields=Counter();linked=set()
    for ds in sorted(names-{"tasks"}):
        for same,a,b in compare(get,before,commit,*sequences(ds)):
            if same:tally["byte_identical_row_comparisons"]+=same;continue
            require(a is not None and b is not None,"Maintenance added or removed an entity")
            if a==b:tally["byte_identical_row_comparisons"]+=1;continue
            obj=json.loads(a);after=json.loads(b);marked=0
            for _,field in objects_with_paths(obj):
                tid=field.get("review_task_id")
                if tid in all_due and field.get("status")=="unknown":
                    field["status"]="unknown_review_required";linked.add(tid);marked+=1
            require(marked and obj==after,"Maintenance changed an unrelated entity field in "+ds)
            fields[ds+".jsonl"]+=marked;changed[ds+".jsonl"]+=1;tally["changed_rows"]+=1
    require(standalone==report.get("standalone_bibliographic_field_tasks",{}) and linked.isdisjoint(standalone)
            and linked|standalone.keys()==all_due and dict(changed)==report["changed_records_by_dataset"] and dict(fields)==report["fields_by_dataset"],"Maintenance field-to-task correspondence changed")
    paths=set(git(ROOT,"diff","--name-only","--no-renames",before,commit,"--",*CANONICAL).decode().splitlines())
    verified_extra=set()
    inactive=paths-permitted
    if inactive:
        # The first follow-up staging pass stopped after two standalone
        # bibliographic fields were identified. Its immutable intermediate
        # chunks were retained by the second pass and have never been indexed.
        require(report["startup_inventory"]=="temp/reports/RUN-0015-review-clock-inventory.json"
                and len(inactive)==22,"Unexpected unindexed maintenance files")
        tail=parts_for("tasks",old)[-1]
        baseline_tail=unpack(get(before,"temp/"+tail["path"]),tail)
        tail_hashes={sha(line) for line in baseline_tail.splitlines(keepends=True)}
        active_paths={"temp/"+p["path"] for d in new["datasets"].values() for p in d["parts"]}
        baseline_paths={"temp/"+p["path"] for d in old["datasets"].values() for p in d["parts"]}
        rejected_stamps=set();checked_ids=set();checked_history=set()
        for path in sorted(inactive):
            fname=PurePosixPath(path)
            require(str(fname.parent)=="temp/partitions/tasks" and path not in active_paths|baseline_paths and path not in lt,
                    "Unindexed file replaced an existing historical path")
            raw=get(commit,path)
            require(fname.suffix==".jsonl" and fname.stem==sha(raw),"Unindexed content address differs")
            for line in raw.splitlines(keepends=True):
                original=sha(line)
                if original in tail_hashes:
                    require(original not in checked_history,"Duplicated unindexed historical row")
                    checked_history.add(original);continue
                event=json.loads(line);tid=event["task_id"]
                require(tid in added and tid not in checked_ids and event["event_sequence"]==added[tid][0],
                        "Unindexed row does not map uniquely to the active task event")
                when=event["updated_at_utc"];rejected_stamps.add(when)
                require(as_of<=datetime.fromisoformat(when)<datetime.fromisoformat(evaluated),"Unindexed task time outside the two passes")
                event["updated_at_utc"]=evaluated
                require(sha(encoded(event))==added[tid][1],"Unindexed row differs from the authoritative task beyond its timestamp")
                checked_ids.add(tid)
            verified_extra.add(path)
        require(len(rejected_stamps)==1,"More than one inactive preparation pass")
        tally["inactive_staging_files"]=len(inactive)
        tally["inactive_repeated_task_events_excluded"]=len(checked_ids)
        tally["inactive_repeated_historical_tail_rows_excluded"]=len(checked_history)
    require(not paths-permitted-verified_extra,"Unreported maintenance path")
    return tally
