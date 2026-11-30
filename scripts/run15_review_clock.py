"""Re-evaluate original unknown-field clocks against an identified, already synchronized Git revision."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from checkpoint_cp10 import TERMINAL
from escalate_unknown_run7 import parts_for
from history_run10 import blobs
import run15_deadlines as maintenance
from run15_frontier import RUN, CP
from search_run11_bibliography import ROOT,TEMP,read,stamp

INVENTORY="temp/reports/RUN-0015-review-clock-inventory.json"
REPORT="temp/reports/RUN-0015-review-clock-applied.json"
def inventory(rev,when,cache=None):
    rev=subprocess.check_output(["git","rev-parse",rev+"^{commit}"],text=True).strip()
    clocks={}
    cutoff=datetime.fromisoformat(when)
    utc_start=datetime.fromisoformat(read(maintenance.STATE)["started_at_utc"])
    if cutoff<utc_start or cutoff>datetime.now(timezone.utc):raise ValueError("Review time outside the active run")
    with blobs(ROOT) as get:
        manifest=json.loads(get(rev,maintenance.MANIFEST))
        for p in parts_for("tasks",manifest):
            raw=get(rev,"temp/"+p["path"])
            if sha256(raw).hexdigest()!=p["sha256"]:raise ValueError("Historical task part differs")
            for line in raw.splitlines():
                if b'"unknown_since_utc"' not in line or b'"unknown_since_utc":null' in line:continue
                t=json.loads(line)
                if t.get("unknown_since_utc"):
                    clocks[t["task_id"]]=(t["unknown_since_utc"],t["deadline_at_utc"],t["task_state"],
                        t.get("overdue") is True and t["priority"] in ("high","critical","urgent"),t["event_sequence"])
    active={k:v for k,v in clocks.items() if v[2] not in TERMINAL}
    due={k:v for k,v in active.items() if datetime.fromisoformat(v[1])<=cutoff}
    pending={k:v for k,v in due.items() if not v[3]};h=sha256()
    for k,v in sorted(pending.items()):
        h.update((json.dumps([k,v[0],v[1],v[4]],separators=(",",":"))+"\n").encode())
    later=min((v[1] for v in active.values() if datetime.fromisoformat(v[1])>cutoff and not v[3]),default=None)
    doc=dict(run_id=RUN,scope_id="SCOPE-0001",target_checkpoint=CP,maintenance_only=True,evaluated_at_utc=when,
        base_commit=rev,open_unknowns=len(active),due_at_launch=len(due),already_escalated=len(due)-len(pending),
        first_escalations_due=len(pending),pending_set_sha256=h.hexdigest(),next_unupgraded_deadline_utc=later,
        field_time_basis="Original persisted unknown_since_utc and deadline_at_utc, evaluated at this follow-up audit.",
        task_events=0,field_transitions=0,external_requests=0,manual_reviews=0)
    if cache:cache.write_text(json.dumps(dict(todo=pending),separators=(",",":")))
    return pending,doc
def main():
    ap=argparse.ArgumentParser();ap.add_argument("action",choices=("inventory","stage"));ap.add_argument("--rev");ap.add_argument("--cache",type=Path);ap.add_argument("--stage",type=Path);args=ap.parse_args()
    inv=ROOT/INVENTORY
    if args.action=="inventory":
        if inv.exists():raise ValueError("The review clock inventory is already frozen")
        pending,doc=inventory(args.rev or "HEAD",stamp(),args.cache)
        maintenance.put_json(ROOT,INVENTORY,doc);print(len(pending),doc["next_unupgraded_deadline_utc"],flush=True);return
    evidence=read(inv)
    if args.cache and args.cache.exists():
        targets=read(args.cache)["todo"]
    else:targets,rebuilt=inventory(evidence["base_commit"],evidence["evaluated_at_utc"]);assert rebuilt==evidence
    h=sha256()
    for tid,r in sorted(targets.items()):h.update((json.dumps([tid,r[0],r[1],r[4]],separators=(",",":"))+"\n").encode())
    if len(targets)!=evidence["first_escalations_due"] or h.hexdigest()!=evidence["pending_set_sha256"]:raise ValueError("Review clock inventory changed")
    maintenance.stage_maintenance(args.stage,None,evidence=(targets,evidence),inventory_path=INVENTORY,report_path=REPORT)
if __name__=="__main__":main()
