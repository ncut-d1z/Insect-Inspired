"""Record the quantitative research delta against the archived CP16 ledgers and the valid CP15 checkpoint."""
from collections import Counter
from datetime import datetime,timedelta
from hashlib import sha256
from pathlib import Path
import json
import subprocess
from run15_frontier import RUN,CP,STATE,REPORTS
from run15_resume import build,INDEX,encoded
from storage import matching_logical
from search_run11_bibliography import ROOT,TEMP,OUT,digest,read,stamp

REP=TEMP/"reports"
ACCOUNT=REP/(RUN+"-reference-accounting.json")
def commit_files():
    names=subprocess.check_output(["git","ls-tree","-r","--name-only","HEAD","--","temp/query-results"]).decode().splitlines()
    return sorted(ROOT/n for n in names if Path(n).name.startswith("Q-RUN15-"))
def apply():
    idx,pending=build()
    if encoded(read(INDEX))!=encoded(idx):raise ValueError("Publish an up-to-date resume index")
    state=read(STATE);hist=read(TEMP/"validation/run15-recovery.json")
    tx=[read(ROOT/r["path"]) for r in idx["appended_queues"]]
    src={};unresolved=Counter();positions=Counter();new_versions=set();sides={}
    adds=Counter();empty=[]
    for entry,part in zip(idx["appended_queues"],tx,strict=True):
        src[entry["path"]]=entry["sha256"];adds.update(part["added_counts"])
        for row in part["coverage"]:
            positions.update(row["positions"]);unresolved.update(row["unresolved"])
            if not sum(row["positions"].values()):empty.append(row)
        for tid in part["datasets"]["tasks"]["appended_ids"]:
            if tid.startswith("T-R15-CITED-"):new_versions.add(tid)
        for k,v in part.get("side_reviews",{}).items():
            if k in sides:raise ValueError("Duplicate scientific review "+k)
            sides[k]=v
    noent=len(empty);visited=idx["canonical_parents"];nxt=idx["next_parent"];now=stamp()
    screening=read(REP/(RUN+"-version-positions.json"))
    closed=sides.get("journal_issues",{}).get("original_versions_supported",0)
    if "journal_issues" in sides:
        closed=sum(r["manual_reviewed"] and r["version_supported"] for r in read(REP/(RUN+"-cited-journal-issues.json"))["items"])
    closed+=sides.get("print_issue_exceptions",{}).get("ordinary_issues_confirmed",0)
    closed+=sides.get("older_issue_adjudications",{}).get("closed_tickets",0)
    closed+=sides.get("historical_title_variants",{}).get("closed_tickets",0)
    focal=Counter()
    for k in ("entities_and_abstracts","circuit_entities_and_abstracts","natural_entities_and_abstracts","course_entities_and_abstracts"):
        focal.update(sides.get(k,{}))
    recovered=sides.get("original_preprint_references",{}).get("recovered_bibliographies",0)
    records=commit_files();requests=Counter();status=Counter();actual=0
    for p in records:
        q=read(p);c=q["external_request_count"]
        if c!=1 or q["query_id"]!=p.stem:raise ValueError("Unattributable external request")
        requests[q["source_id"]]+=c;status[q["status"]]+=1;actual+=c
    allmanual=adds["manual-reviews"]
    root=read(TEMP/"partitions/manifest.json")["datasets"];counts={k:r["logical_records"] for k,r in root.items()}
    for n in ("works","citation-edges","reference-occurrences"):
        if counts[n+".jsonl"]!=hist["logical_ledger_records"][n+".jsonl"]+adds[n]:raise ValueError("Unexpected canonical count "+n)
    latest_evidence={}
    for p in sorted(REPORTS.glob("*.json")):
        r=read(p)
        if r["next_index"]>visited:latest_evidence[p.name]=dict(first=r["first_key"],next=r["next_key"],parents=r["parent_count"],parents_with_rows=r["parents_with_rows"],positions=r["source_positions"])
    original=hist["logical_ledger_records"]
    next_work=next(matching_logical("works.jsonl",{"work_id":{nxt["work_id"]}}))
    if next_work["work_key"]!=nxt["work_key"]:raise ValueError("Next queue identity differs")
    versions=dict(inherited=1757,baseline_previously_screened_still_open=len(screening["previously_screened_still_open"]),
        newly_screened_inherited_tickets=screening["new_tickets_screened"],new_occurrences_checked=screening["new_occurrences_checked"],
        publisher_positions_rebound=screening["source_positions_rebound"],closed_original_version_tickets=closed,new_version_tickets=len(new_versions),
        outstanding=1757-closed+len(new_versions))
    if "historical_title_variants" in sides:versions["historical_title_variants"]=sides["historical_title_variants"]
    if "digital_component_pages" in sides:versions["digital_component_pages"]=sides["digital_component_pages"]
    if "older_issue_adjudications" in sides:versions["older_issue_adjudications"]=sides["older_issue_adjudications"]
    science=dict(versions=versions,orcid_publication_decisions=sides.get("orcid_publication_decisions",{}),entities_and_abstracts=dict(focal),publication_awards=sides.get("publication_awards",{}),
        inherited_and_current_assessments=dict(active=72,eligible=63,fully_resolved=0,new_eligible=0,new_fully_resolved=0))
    maintenance=read(REP/(RUN+"-deadlines-applied.json")) if (REP/(RUN+"-deadlines-applied.json")).is_file() else {}
    study=dict(run_id=RUN,checkpoint_id=CP,scope_id=state["scope_id"],observed_at_utc=now,source_frontier_sha256=state["source_frontier_sha256"],
        visited=visited,canonical_parents=visited,with_entries=visited-noent,without_entries=noent,positions=dict(positions),canonical_positions=sum(positions.values()),
        resolved_positions=sum(positions.values())-sum(unresolved.values()),unresolved_positions=sum(unresolved.values()),original_bibliographies_verified_complete=0,
        canonical_input_hashes=src,added_counts=dict(adds),new_backward_works=adds["works"],new_backward_edges=adds["citation-edges"],
        new_crossdate_tasks=len(new_versions),unresolved_versions=versions["outstanding"],no_visible_positions=empty,remaining_original_parents=idx["remaining_original_parents"],
        next_original_key=nxt["work_key"],next_title=next_work["canonical_title"],next_doi=nxt.get("doi"),next_task_id=nxt["task_id"],
        next_frontier_count=len(pending),next_frontier_sha256=idx["worklist_sha256"],inherited_empty=512,still_empty_total=512+noent-recovered,
        historical_gap_recheck=sides.get("gaps",{}),source_evidence_ahead_of_ledger=latest_evidence,scientific_reviews=science,
        original_counts=original,canonical_counts=counts,manual_review_items=allmanual,external_requests_in_remote=actual,requests_by_source=dict(requests),
        requests_by_status=dict(status),maintenance=dict(startup_due=maintenance.get("startup_due"),already_upgraded=maintenance.get("already_escalated_at_launch"),new_priority_events=maintenance.get("task_events_appended",0),linked_field_transitions=maintenance.get("corresponding_field_transitions",0)),
        last_valid_checkpoint="CP-0015",operational_start_checkpoint="CP-0016",closure_established=False)
    later_path=REP/(RUN+"-review-clock-applied.json")
    if later_path.exists():
        follow=read(later_path)
        study["maintenance"].update(followup_evaluated_at_utc=follow["launch_evaluated_at_utc"],
            followup_new_priority_events=follow["task_events_appended"],followup_linked_field_transitions=follow["corresponding_field_transitions"])
    inactive_proof=TEMP/"validation/run15-inactive-staging-partitions.json"
    if inactive_proof.is_file():
        excluded=read(inactive_proof)["counts"]
        study["maintenance"]["inactive_partitions"]={k:excluded[k] for k in (
            "inactive_staging_files","inactive_repeated_task_events_excluded","inactive_repeated_historical_tail_rows_excluded")}
        study["maintenance"]["inactive_partition_proof"]=inactive_proof.relative_to(ROOT).as_posix()
    study["last_canonical_readback"]=None
    proofs=sorted((TEMP/"validation").glob("run15-canonical-*-readback.json"))
    for path in proofs:
        receipt=read(path)
        if receipt["canonical_counts"]["works"]==counts["works.jsonl"]:
            study["last_canonical_readback"]={"path":path.relative_to(ROOT).as_posix(),"sha256":digest(path),"commit":receipt["checked_commit"]}
    ACCOUNT.write_bytes(encoded(study)+b"\n")
    parent="temp/snapshots/checkpoints/"+state["start_checkpoint_id"]+".json"
    state.update(checkpoint_commit=state["start_commit_sha"],last_accounted_at_utc=now,canonical_watermark_at_utc=tx[-1]["created_at_utc"],next_backward_frontier=INDEX.relative_to(ROOT).as_posix(),
        next_backward_count=len(pending),canonical_parent_cursor=visited,source_accounting=ACCOUNT.relative_to(ROOT).as_posix(),
        version_review_file="temp/reports/RUN-0015-cited-journal-issues.json",abstract_review_file="temp/reports/RUN-0015-focal-reviews.json",
        recovered_checkpoint_id=state["operational_start_checkpoint_id"],start_sync_gate=dict(checked_requested_commit=state["start_commit_sha"],checkpoint_sha256=digest(ROOT/parent),independent_tree=hist["tree"]),
        budget_deadline_utc=(datetime.fromisoformat(state["started_at_utc"])+timedelta(hours=state["budget"]["wall_clock_hours"])).isoformat().replace("+00:00","Z"),
        external_requests_used=actual,manual_review_items_used=allmanual,paid_spend=0)
    if allmanual==state["budget"]["manual_review_items"]:
        last_manual=read(REP/(RUN+"-course-reviews.json"))["reviewed_at_utc"]
        state.update(status="paused_budget",research_activity="paused_budget",research_stop_reason="manual_review_limit",
                     last_manual_review_utc=last_manual,formal_validation="pending",closure=False)
        study["research_activity"]="paused_budget"
        study["budget_stop_reason"]="manual_review_limit"
        study["last_manual_review_utc"]=last_manual
        ACCOUNT.write_bytes(encoded(study)+b"\n")
    STATE.write_bytes(encoded(state)+b"\n")
    print(visited,dict(adds),versions["outstanding"],len(pending),nxt["work_key"],actual,allmanual)
def narrative(study,cp=None,proofs=None):
    s=study;v=s["scientific_reviews"]["versions"];f=s["scientific_reviews"]["entities_and_abstracts"];g=s["historical_gap_recheck"];m=s["maintenance"]
    a=s["scientific_reviews"]["inherited_and_current_assessments"];w=s["canonical_counts"]
    award=s["scientific_reviews"]["publication_awards"]
    rows=[
        "# RUN-0015 研究进度",
        "研究从 CP-0015 最近有效检查点和 CP-0016 已归档的增量继续。CP-0016 保留 invalid / paused_budget。以下计数从 Yang2003 所在工单开始。",
        "| 阶段 | 本轮已入库 | 剩余缺口 |\n| --- | --- | --- |\n"
        f"| P3 | {s['visited']:,} 篇母文献中 {s['with_entries']:,} 篇取得条目。登记 {s['canonical_positions']:,} 个来源位置，新增 {s['new_backward_works']:,} 篇规范文献和 {s['new_backward_edges']:,} 条引文边。 | {s['unresolved_positions']:,} 个位置仍待辨认。新批次中 {s['without_entries']:,} 篇暂未取得书目。 |\n"
        f"| P4 | 继承的 {v['inherited']:,} 件原版疑义中，新筛查 {v['newly_screened_inherited_tickets']:,} 件，{v['publisher_positions_rebound']} 件重定位至施引来源。累计以版本证据关闭 {v['closed_original_version_tickets']} 件。 | 新增 {v['new_version_tickets']} 件，合计 {v['outstanding']:,} 件待核实。 |\n"
        f"| P5 | 已核对 {f['checked_bylines']} 篇的 {f['checked_byline_positions']} 个署名位置、{f['deposited_affiliation_strings']} 条发表时机构记录和 {f['indexed_funding_entries']} 条资助记录，其中 {f['identified_grant_strings']} 条有编号。 | 新确认项目 {f['new_confirmed_projects']} 项。目录所列资助和作者的具体项目角色分别登记。 |\n"
        f"| P6 | 新登记 {f['reviewed_abstracts']} 份有来源的中文摘要和证据边界。全库 {a['active']} 项活跃评估，{a['eligible']} 项达标。 | {a['fully_resolved']} 项完全解决，依赖正文、图表或实验复算的判断继续待核实。 |",
        f"累计 {w['works.jsonl']:,} 篇规范文献、{w['citation-edges.jsonl']:,} 条引文边。队列保留 {s['next_frontier_count']:,} 篇，下一篇为 {s['next_original_key']}，《{s['next_title']}》，DOI 为 {s['next_doi'] or '未登记'}，工单为 `{s['next_task_id']}`。",
    ]
    if g:
        rows.append(f"512 篇历史空书目均已补核，{g['outcomes']['index_does_not_report_references']} 篇能对应到目录记录，{g['outcomes']['no_unique_supported_match']} 篇尚缺唯一匹配，恢复 {g['recovered_positions']} 个位置。含本轮新增的空书目，尚有 {s['still_empty_total']} 篇未取得可见条目。")
    if v.get("digital_component_pages"):
        parts=v["digital_component_pages"]
        rows.append(f"逐项核对 {parts['printed_titles']} 篇纸本与数字分件，涉及 {parts['distinct_citation_tasks']} 个施引工单。{parts['whole_page_ranges_with_exact_doi_cover']} 篇的全页段由 {parts['confirmed_component_dois']} 个 DOI 连续覆盖。另有两分件共享第 404 页。纸本与规范实体的对应继续待核实。")
    o=s["scientific_reviews"].get("orcid_publication_decisions")
    if o:
        rows.append(f"逐人复核 {o['orcid_profiles']} 个 ORCID，覆盖 {o['unique_papers']} 篇论文的 {o['signed_positions_reviewed']} 个署名位置。公开作品题名与 DOI 支持 {o['exact_orcid_profile_title_and_doi_matches']} 个位置，另有 {o['additional_publisher_id_matches']} 个由出版者的 ORCID 支持。补入 {o['new_canonical_orcid_fields']} 个人物标识；{o['profiles_with_multiple_local_people']} 组内部人物编号仍待消歧。")
    if award:
        rows.append("Linander2017 的论文资助已关联到既有瑞典研究理事会项目 2014-4762。另一个资助号的两种拼写继续待核。")
    rows.append(f"启动时有 {m['startup_due']:,} 项到期，其中 {m['already_upgraded']:,} 项此前已经升级。本轮启动维护新增 {m['new_priority_events']:,} 条优先级事件、{m['linked_field_transitions']:,} 条关联字段转换。")
    if "followup_new_priority_events" in m:
        rows.append(f"运行期间另有 {m['followup_new_priority_events']:,} 项按原始时钟到期并升级，伴随 {m['followup_linked_field_transitions']:,} 条关联字段转换。")
    if "inactive_partitions" in m:
        p=m["inactive_partitions"]
        rows.append(f"首次暂存留下 {p['inactive_staging_files']} 个非活动分片。逐行核对确认其中 {p['inactive_repeated_task_events_excluded']:,} 条重复工单事件和 {p['inactive_repeated_historical_tail_rows_excluded']:,} 条历史尾部记录均已排除在队列计数之外。[核对回执](../validation/run15-inactive-staging-partitions.json)")
    rows.append(f"截至本表口径，GitHub 保存实际来源请求 {s['external_requests_in_remote']}/2,000 次，已入库人工复核 {s['manual_review_items']}/200 项。研究限于书目、摘要和参考文献列表。")
    if s.get("research_activity")=="paused_budget":
        rows.append("本轮人工复核已达 200 项。来源回执、规范账本和队列已保存，后续研究从上述工单接续。")
    if s["last_canonical_readback"]:
        r=s["last_canonical_readback"];rows.append("最近一批规范数据已回读。提交 `"+r["commit"]+"`。 [文件哈希与计数](../"+r["path"].removeprefix("temp/")+")")
    if proofs and cp:
        rows.append(f"CP-0017 的语义审计发现 {proofs['cp17-data-audit.json']['error_count']} 项错误、{proofs['cp17-data-audit.json']['warning_count']} 项警告。检查点覆盖、导出和回执记录分别保存。")
    rows.append("[续研队列](RUN-0015-next-frontier.json) · [计数对账](RUN-0015-reference-accounting.json) · [逐项版本核对](RUN-0015-older-journal-adjudications.json) · [回路摘要](RUN-0015-circuit-reviews.json) · [启动维护](RUN-0015-deadlines-applied.json)")
    return "\n\n".join(rows)+"\n"

if __name__=="__main__":
    apply()
    (REP/"P3-P6-RUN0015.md").write_text(narrative(read(ACCOUNT)),encoding="utf-8")
