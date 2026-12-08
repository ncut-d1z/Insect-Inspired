"""Bind CP15 checkpoint files to the verified CP14 parent and frozen RUN13 evidence."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
import gc
from pathlib import Path

from audit_cp10 import input_digest, input_snapshot
from audit_run11_checkpoint import run as data_audit
from checkpoint_cp10 import require, validate_checkpoint
from checkpoint_run12 import head, exports, delivery
from coverage_run10 import collect
from escalate_unknown_run7 import git
from export_checkpoint_windows import WEB_FILES
from finalize_run11 import gather
from history_run11 import audit as history_audit
from partitioned_checkpoint import checkpoint_files, load_checkpoint, write_checkpoint
from partitioned_research_json import encode, put, sha
from search_run11_bibliography import ROOT, TEMP, SCOPE, digest, read, stamp
from verify_run12_remote import verify

RUN = "RUN-0013"
CP = "CP-0015"
STATE = TEMP / "runs" / (RUN + ".json")
SNAP = Path("temp/snapshots/checkpoints/CP-0015.json")
HISTORY = Path("temp/validation/cp15-history.json")
INPUTS = Path("temp/validation/cp15-inputs.json")
POST = "temp/validation/cp15-post-push.json"
PRE = TEMP / "validation/cp15-export-readback.json"
REPORT = TEMP / "reports/P3-P6-CP0015.md"
TAG = "cp15"


def configure(run_id):
    global RUN, CP, STATE, SNAP, HISTORY, INPUTS, POST, PRE, REPORT, TAG
    RUN = run_id
    STATE = TEMP / "runs" / (RUN + ".json")
    CP = read(STATE)["target_checkpoint_id"]
    TAG = "cp" + str(int(CP[3:]))
    SNAP = Path("temp/snapshots/checkpoints") / (CP + ".json")
    HISTORY = Path("temp/validation") / (TAG + "-history.json")
    INPUTS = Path("temp/validation") / (TAG + "-inputs.json")
    POST = "temp/validation/" + TAG + "-post-push.json"
    PRE = TEMP / "validation" / (TAG + "-export-readback.json")
    REPORT = TEMP / "reports" / ("P3-P6-" + CP.replace("-","") + ".md")


def frozen_files():
    tracked = set(git(ROOT,"ls-files","-z").decode().split("\0")) - {""}
    excluded = {"README.md", "temp/progress.md", "temp/change-log.md", "ref.bib", *WEB_FILES,
                SNAP.as_posix(), HISTORY.as_posix(), INPUTS.as_posix(), REPORT.relative_to(ROOT).as_posix()}
    return {p for p in tracked-excluded if not p.startswith(("temp/validation/"+TAG+"-","temp/exports/","temp/snapshots/checkpoints/"+CP+"/"))}


def prepare(out):
    require(out.is_absolute() and not out.exists() and not out.is_relative_to(ROOT), "Use a fresh independent output")
    require(not git(ROOT,"status","--porcelain").strip(),"Commit and verify all inputs first")
    run = read(STATE)
    parent = read(TEMP/"snapshots/checkpoints"/(run["start_checkpoint_id"]+".json"))
    require(parent["status"]=="valid" and run["start_checkpoint_id"]==parent["checkpoint_id"],"Different parent checkpoint")
    revision = head()
    when = stamp()
    # Both readers bind to the same frozen inputs. Keep the large cursor set in this process.
    with ProcessPoolExecutor(max_workers=1) as workers:
        historical_scan = workers.submit(history_audit,revision,STATE)
        counts,coverage,cursors,opened = collect(when,RUN,readonly_cursors=True)
        history = historical_scan.result()
    require(history["historical_rows_lost"]==0 and history["parent_checkpoint_sha256"]==run["start_sync_gate"]["checkpoint_sha256"],"Historical records differ")
    study = read(ROOT/run["source_accounting"])
    coverage["recursive_cursor"] = {k:study[k] for k in ("canonical_parents","remaining_original_parents","next_original_key","without_entries","new_backward_works")}
    coverage["recursive_cursor"]["continuing_tasks"] = study["next_frontier_count"]
    inputs = input_snapshot(ROOT,frozen_files())
    require(head()==revision,"Research inputs changed during preparation")
    out.mkdir(parents=True)
    put(out/HISTORY,encode(history)+b"\n")
    put(out/INPUTS,encode(inputs)+b"\n")
    data = dict(checkpoint_id=CP,parent_checkpoint_id=parent["checkpoint_id"],scope_id=SCOPE,schema_version=parent["schema_version"],
                created_at_utc=when,task_cursor_state=cursors,query_log_high_watermark=counts["queries"],counts=counts,coverage=coverage,
                unresolved_tasks=opened,failure_reasons=["数据、导出及远端回读验收进行中。","递归书目、具体版次与科学证据仍有待核实事项。"],
                artifact_hashes={},status="invalid",validation_results=dict(state="pending",input_manifest=INPUTS.as_posix(),input_commit=revision,
                input_digest_sha256=input_digest(inputs),history_file=HISTORY.as_posix(),history_sha256=digest(out/HISTORY),research_closure_established=False))
    validate_checkpoint(ROOT,data)
    write_checkpoint(out/SNAP,data)
    del data,cursors,opened
    gc.collect()
    restored = load_checkpoint(out/SNAP,readonly_cursors=True)
    validate_checkpoint(ROOT,restored)
    files = [*checkpoint_files(out/SNAP),out/HISTORY,out/INPUTS]
    put(out/"candidate-files.json",encode({p.relative_to(out).as_posix():dict(bytes=p.stat().st_size,sha256=digest(p)) for p in files})+b"\n")
    print("Candidate files",len(files),"task cursors",len(restored["task_cursor_state"]),flush=True)


def seal(qa):
    require(not git(ROOT,"status","--porcelain").strip(),"Complete candidate publication first")
    run = read(STATE)
    public = read(ROOT/SNAP)
    bound = digest(ROOT/SNAP)
    revision = head()
    require(public["status"]=="invalid" and public["validation_results"]["state"]=="pending","Unexpected candidate state")
    inputs = read(ROOT/INPUTS)
    require(set(inputs)==frozen_files() and inputs==input_snapshot(ROOT,inputs) and input_digest(inputs)==public["validation_results"]["input_digest_sha256"]
            and digest(ROOT/HISTORY)==public["validation_results"]["history_sha256"],"Frozen evidence changed")
    proofs = gather(qa,public,bound,checkpoint=CP,prereadback=PRE)
    if RUN == "RUN-0015":
        from run15_accounting import narrative
    elif RUN == "RUN-0014":
        from run14_accounting import narrative
    else:
        from run13_accounting import narrative
    study = read(ROOT/run["source_accounting"])
    until = datetime.fromisoformat(run["started_at_utc"])+timedelta(hours=run["budget"]["wall_clock_hours"])
    cp = load_checkpoint(ROOT/SNAP,readonly_cursors=True)
    require(cp["coverage"]["unknown_review"]["unupgraded_overdue_tasks"]==0,"Due field review maintenance is pending")
    next_due = cp["coverage"]["unknown_review"]["next_deadline_utc"]
    if next_due:
        until = min(until, datetime.fromisoformat(next_due))
    now = stamp()
    files = {TEMP/"validation"/k:encode(v)+b"\n" for k,v in proofs.items()}
    files[REPORT] = narrative(study,cp,proofs).encode()
    log = TEMP/"change-log.md"
    files[log]=(log.read_text("utf-8").rstrip()+"\n\n## "+CP+"\n\n"+now+"。保存分批检索结果、原始来源和复核证据。[阶段报告](reports/"+REPORT.name+")\n").encode()
    progress=TEMP/"progress.md"
    title,body=progress.read_text("utf-8").split("\n",1)
    files[progress]=(title+"\n\n## "+CP+"\n\n"+now+"。P3–P6 继续开放。下一游标为 "+study["next_original_key"]+"。[研究与缺口](reports/"+REPORT.name+")\n\n"+body.lstrip()).encode()
    rd=ROOT/"README.md"; text=rd.read_text("utf-8"); left=text.index("执行状态统一记录于 ");right=text.index("\n\n",left)
    files[rd]=(text[:left]+"执行状态统一记录于 [进度追踪](temp/progress.md)。最近有效检查点为 ["+CP+"]("+SNAP.as_posix()+")。[本轮报告]("+REPORT.relative_to(ROOT).as_posix()+")记录研究成果、来源缺口及续检游标。"+text[right:]).encode()
    run.update(status="checkpoint_validated_partial",sealed_at_utc=now,final_checkpoint_id=CP,closure=False)
    if RUN=="RUN-0015":run["formal_validation"]="passed"
    files[STATE]=encode(run)+b"\n"
    cp["status"]="valid"
    cp["failure_reasons"]=cp["failure_reasons"][1:]
    cp["coverage"]["derived_views"]=dict(state="validated",counts=proofs[TAG+"-export-validation.json"]["counts"],hash_manifest="temp/validation/"+TAG+"-determinism.json")
    cp["validation_results"].update(state="passed",data_audit="passed",exports="passed",native_bibtex="passed",offline_browsers=2,
            data_audit_errors=0,data_audit_warnings=proofs[TAG+"-data-audit.json"]["warning_count"],existing_records_lost=0,
            audited_candidate_sha256=bound,audited_candidate_commit=revision,updated_at_utc=now,post_commit_receipt=POST,
            run_finalization_fields=["status","sealed_at_utc","final_checkpoint_id","closure"])
    if RUN=="RUN-0015":cp["validation_results"]["run_finalization_fields"].append("formal_validation")
    tracked=set(git(ROOT,"ls-files","-z").decode().split("\0"))-{""}
    names=(tracked|{p.relative_to(ROOT).as_posix() for p in files})-{SNAP.as_posix(),POST}
    # In a sparse research checkout historical derived-view parts may live only in
    # Git. Accept that route exclusively for tracked skip-worktree export entries.
    skipped=set()
    if RUN=="RUN-0015":
        skipped={line[2:] for line in git(ROOT,"ls-files","-t","--","temp/exports").decode().splitlines() if line.startswith("S ")}
    def artifact_digest(name):
        path=ROOT/name
        if path.is_file():return digest(path)
        require(name in skipped and name.startswith("temp/exports/"),"Missing physical input "+name)
        return sha(git(ROOT,"cat-file","blob",revision+":"+name))
    cp["artifact_hashes"]={n:sha(files[ROOT/n]) if ROOT/n in files else artifact_digest(n) for n in sorted(names)}
    validate_checkpoint(ROOT,cp)
    require(datetime.now(timezone.utc)<until,"Time budget or next task deadline reached before formal validation")
    for p,data in files.items():put(p,data)
    write_checkpoint(ROOT/SNAP,cp)
    require(read(ROOT/SNAP)["task_collections_sha256"]==public["task_collections_sha256"] and
            all(artifact_digest(n)==h for n,h in cp["artifact_hashes"].items()) and datetime.now(timezone.utc)<until,"Inspect local seal before publication")
    print("Sealed",CP,len(names),"files",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","exports","plan","stage","audit","verify","seal"))
    parser.add_argument("--directory",required=True,type=Path)
    parser.add_argument("--kind",choices=("candidate","export-parts","exports"))
    parser.add_argument("--group",type=int)
    parser.add_argument("--repo",type=Path)
    parser.add_argument("--candidate-file",type=Path)
    parser.add_argument("--second-directory",type=Path,help="Optional fresh directory on another volume for the second complete generation")
    parser.add_argument("--run-id",choices=("RUN-0013","RUN-0014","RUN-0015"),default="RUN-0013")
    parser.add_argument("--output",type=Path)
    a=parser.parse_args();configure(a.run_id);directory=a.directory.resolve()
    if a.action=="prepare":prepare(directory)
    elif a.action=="exports":exports(directory,checkpoint=CP,candidate_file=a.candidate_file or SNAP,second_directory=a.second_directory)
    elif a.action=="audit":data_audit(directory/"data-audit.json",directory/"schema-parts.json",directory/"staged-exports.sha256",candidate=ROOT/SNAP,state_file=STATE)
    elif a.action=="verify":verify(a.repo.resolve(),"refs/verification/run"+str(int(RUN[4:])),directory.parent,a.output.resolve(),directory/"determinism.json",snapshot_path=SNAP,post_path=POST,checkpoint_id=CP,run_id=RUN)
    elif a.action=="seal":seal(directory)
    else:delivery(a.action,directory,a.kind,a.group,checkpoint=CP)
