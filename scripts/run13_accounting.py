"""Freeze exactly the published RUN13 parents, sources, manual evidence and recursive continuation."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from checkpoint_cp10 import require
from escalate_unknown_run7 import git
from partitioned_research_json import encode, put
from search_run11_bibliography import OUT, ROOT, TEMP, digest, read, stamp
from storage import iter_logical, matching_logical

RUN="RUN-0013"
CP="CP-0015"
REPORTS=TEMP/"reports"
STATE=TEMP/"runs"/(RUN+".json")
ACCOUNT=REPORTS/(RUN+"-reference-accounting.json")
FRONTIER=REPORTS/(RUN+"-next-frontier.json")
VERSIONS=REPORTS/(RUN+"-version-reviews.json")
VERSION_ADDENDUM=REPORTS/(RUN+"-version-addendum.json")
ENDPOINTS=REPORTS/(RUN+"-version-endpoint-disposition.json")
GAPS=REPORTS/(RUN+"-gap-reviewed.json")
INSECT_ADDENDUM=REPORTS/(RUN+"-insect-addendum.json")
AFFILIATION_ADDENDUM=REPORTS/(RUN+"-affiliation-addendum.json")
CHAPTER_REVIEW=REPORTS/(RUN+"-Wiltschko-chapter-identity.json")
CHAPTER_REGRESSION=REPORTS/(RUN+"-chapter-regression.json")
CHAPTER_CORRECTION=REPORTS/(RUN+"-chapter-correction-transaction.json")


def verify_inputs(obj,inputs,historical,checkpoint_commit):
    for name,expected in obj.get("input_receipts",{}).items():
        if name.startswith("temp/partitions/") and name.endswith("/"+expected+".jsonl"):
            if name not in historical:
                anchors=dict.fromkeys([checkpoint_commit,obj.get("before_commit"),obj.get("independently_read_commit")])
                revision=next((r for r in anchors if r and git(ROOT,"ls-tree","--name-only",r,"--",name).strip()),None)
                require(revision and sha256(git(ROOT,"cat-file","blob",revision+":"+name)).hexdigest()==expected,
                        "Historical source partition differs "+name)
                historical[name]=dict(commit=revision,path=name,sha256=expected)
            require(historical[name]["sha256"]==expected,"Historical fingerprint differs "+name)
            continue
        actual=inputs.get(name)
        if actual is None:
            actual=digest(ROOT/name)
            inputs[name]=actual
        require(actual==expected,"Evidence fingerprint changed "+name)


def source_timing(run_id=RUN):
    families=defaultdict(list)
    outcomes=Counter()
    for p in sorted(OUT.glob("Q-RUN"+str(int(run_id[4:]))+"-*.json")):
        r=read(p)
        require(r["external_request_count"]==1 and r["run_id"]==run_id and r["query_id"]==p.stem,"Source receipt identity differs")
        a,b=(datetime.fromisoformat(r[k]) for k in ("requested_at_utc","completed_at_utc"))
        require(a<=b,"Invalid source clock")
        families[r["source_id"]].append((a,b,p.stem))
        outcomes[r["status"]]+=1
    for provider,events in families.items():
        events.sort()
        for (a,b,x),(c,_,y) in zip(events,events[1:]):
            require(b<=c and (provider!="crossref" or (c-a).total_seconds()>=1),"Provider overlap or premature request "+x+" "+y)
    events = sorted((when, change) for requests in families.values() for start, end, _ in requests
                    if start < end for when, change in ((start, 1), (end, -1)))
    active = peak = 0
    for _, change in events:
        active += change
        peak = max(peak, active)
    return dict(requests=sum(outcomes.values()),by_status=dict(outcomes),by_source={k:len(v) for k,v in families.items()},
                max_concurrent_provider_requests=peak,overlaps=0,crossref_short_intervals=0)


def freeze():
    require(not git(ROOT,"status","--porcelain").strip(),"Publish all input files before freeze")
    require(not ACCOUNT.exists() and not FRONTIER.exists(),"Inspect existing immutable freeze")
    run=read(STATE)
    require(run["status"]=="running","Run is not open")
    require(CHAPTER_REGRESSION.is_file() and CHAPTER_CORRECTION.is_file(),"Register the identified chapter/container conflict before freezing")
    src=ROOT/run["source_frontier"]
    require(digest(src)==run["source_frontier_sha256"],"Saved frontier changed")
    original=read(src)["worklist"]
    canonical={p.name:p for p in (REPORTS/(RUN+"-canonical")).glob("*.json")}
    batches={p.name:p for p in (REPORTS/(RUN+"-batches")).glob("*.json")}
    require(canonical.keys()==batches.keys() and canonical,"Outstanding or missing canonical parents")
    stats=Counter();sources=Counter();new=[];inputs={};historical={};empty=[];count=0;side={}
    position_ids=set();new_edge_ids=set()
    for key in sorted(canonical):
        raw,tx=read(batches[key]),read(canonical[key])
        end=raw["next_index"]
        require(raw["starting_index"]==tx["starting_index"]==count and tx["next_index"]==end==count+128,"Missing ordered 128-parent slice")
        require(raw["frontier_sha256"]==run["source_frontier_sha256"],"Source frontier differs")
        require([r["work_id"] for r in raw["worklist"]]==[r["work_id"] for r in tx["coverage"]]==[r["work_id"] for r in original[count:end]],"Parent order differs")
        verify_inputs(raw,inputs,historical,run["start_commit_sha"]);verify_inputs(tx,inputs,historical,run["start_commit_sha"])
        for p in (batches[key],canonical[key]):inputs[p.relative_to(ROOT).as_posix()]=digest(p)
        for parent,registered in zip(raw["worklist"],tx["coverage"],strict=True):
            returned=sum(s["rows"] for s in parent["sources"])+(parent.get("literal") or {}).get("rows",0)
            require(returned==sum(registered["positions"].values()),"Lost returned source position "+parent["work_key"])
            if not returned:empty.append(dict(work_id=parent["work_id"],work_key=parent["work_key"],task_id=parent["task_id"],source_batch=batches[key].relative_to(ROOT).as_posix()))
            sources.update(registered["positions"]);stats["unresolved"]+=sum(registered["unresolved"].values())
            stats["new_main_edges"]+=registered["new_edges"]
        stats.update({"new_all_works":tx["added_counts"].get("works",0),"new_all_edges":tx["added_counts"].get("citation-edges",0)})
        position_ids.update(tx["datasets"]["reference-occurrences"]["appended_ids"])
        new_edge_ids.update(tx["datasets"]["citation-edges"]["appended_ids"])
        stats["new_version_tasks"]+=sum(i.startswith("T-R13-CITED-") for i in tx["datasets"]["tasks"]["appended_ids"])
        new.extend(tx["discovered_worklist"])
        for k,v in tx.get("side_reviews",{}).items():
            require(k not in side,"Double-counted side transaction "+k)
            side[k]=v
        count=end
    plans = sorted((REPORTS/(RUN+"-identities")).glob("*.json"))
    cursor = hits = lookups = groups = negatives = 0
    for path in plans:
        plan = read(path)
        require(plan["starting_index"] == cursor and cursor < plan["next_index"] <= count, "Identity plan ranges differ")
        cursor = plan["next_index"]
        verify_inputs(plan,inputs,historical,run["start_commit_sha"])
        inputs[path.relative_to(ROOT).as_posix()] = digest(path)
        hits += plan["cached_or_canonical_identifier_count"]
        negatives += len(plan.get("same_run_complete_negative_lookups",[]))
        lookups += sum(plan["ids_to_lookup"].values())
        groups += len(plan["groups"])
    require(cursor==count,"Identity plans do not cover every registered parent")
    versions=read(VERSIONS);gaps=read(GAPS)
    version_counts=Counter(versions["counts"])
    entity_abstract_counts=Counter({k:n for k,n in gaps["counts"].items() if k in {
        "reviewed_abstracts","checked_bylines","checked_byline_positions","matched_author_order","conflicting_author_order","deposited_affiliation_strings",
        "deposited_grant_identifiers","new_confirmed_projects","new_eligible_assessments"}})
    side_reports=[(VERSIONS,versions),(GAPS,gaps)]
    require(VERSION_ADDENDUM.is_file()==("run13_version_addendum" in side),"Outstanding version supplement")
    if VERSION_ADDENDUM.is_file():
        extra=read(VERSION_ADDENDUM)
        base_ids={item["task_id"] for item in versions["items"]}
        extra_ids={item["task_id"] for item in extra["items"]}
        require(len(base_ids)==versions["counts"]["reviewed_items"] and len(extra_ids)==extra["counts"]["reviewed_items"]
                and base_ids.isdisjoint(extra_ids),"Duplicate or missing version review")
        version_counts.update(extra["counts"])
        side_reports.append((VERSION_ADDENDUM,extra))
    require(ENDPOINTS.is_file()==("run13_version_endpoints" in side),"Outstanding correction of reference endpoints")
    corrections={}
    if ENDPOINTS.is_file():
        endpoints=read(ENDPOINTS)
        corrections=endpoints["counts"]
        side_reports.append((ENDPOINTS,endpoints))
    require(INSECT_ADDENDUM.is_file()==("run13_insect_addendum" in side),"Outstanding insect abstract supplement")
    if INSECT_ADDENDUM.is_file():
        extra=read(INSECT_ADDENDUM)
        seen={item["work_id"] for item in gaps["focused_reviews"]}
        extra_items=extra.get("items",extra.get("reviews",[]))
        reviewed={item["work_id"] for item in extra_items}
        require(extra_items and len(reviewed)==len(extra_items) and seen.isdisjoint(reviewed),"Duplicate or unbound focal review")
        entity_abstract_counts.update({k:n for k,n in extra["counts"].items() if k in entity_abstract_counts})
        side_reports.append((INSECT_ADDENDUM,extra))
    require(AFFILIATION_ADDENDUM.is_file()==("run13_affiliation_addendum" in side),"Outstanding publication affiliation supplement")
    entity_abstract_counts["new_publication_affiliations"]=0
    entity_abstract_counts["unmapped_affiliation_strings"]=entity_abstract_counts["deposited_affiliation_strings"]
    if AFFILIATION_ADDENDUM.is_file():
        affiliations=read(AFFILIATION_ADDENDUM)
        entity_abstract_counts["new_publication_affiliations"]=affiliations["counts"]["new_publication_affiliations"]
        entity_abstract_counts["unmapped_affiliation_strings"]=affiliations["counts"]["still_unmapped"]
        side_reports.append((AFFILIATION_ADDENDUM,affiliations))
    require(CHAPTER_REVIEW.is_file()==("run13_chapter_review" in side),"Outstanding book and chapter identity review")
    chapters={}
    if CHAPTER_REVIEW.is_file():
        chapter_review=read(CHAPTER_REVIEW)
        chapters=chapter_review["counts"]
        side_reports.append((CHAPTER_REVIEW,chapter_review))
    regression=read(CHAPTER_REGRESSION)
    correction=read(CHAPTER_CORRECTION)
    side_reports.extend(((CHAPTER_REGRESSION,regression),(CHAPTER_CORRECTION,correction)))
    for p,d in side_reports:
        inputs[p.relative_to(ROOT).as_posix()]=digest(p);verify_inputs(d,inputs,historical,run["start_commit_sha"])
    require({"run13_gap_review","run13_version_reviews"} <= set(side),"Evidence not yet registered in the canonical data")
    require(gaps["counts"]["reviewed_parents"]==310,"Incomplete inherited gap reconciliation")
    require(len(position_ids)==sum(sources.values()),"Primary source position IDs are missing or duplicated")
    resolved=unresolved=0
    for position in matching_logical("reference-occurrences.jsonl",{"occurrence_id":position_ids}):
        if position["cited_work_id"] is None:
            unresolved+=1
        else:
            resolved+=1
    require(resolved+unresolved==len(position_ids),"Published primary positions are missing")
    affected_edges={r["id"] for r in correction["datasets"]["citation-edges"]["replacements"]}
    require(affected_edges==set(correction["corrected_edge_ids"])<=new_edge_ids,
            "Historical correction and newly registered edge identifiers differ")
    unsupported_edges=sum(r["verification_status"]=="conflicting" for r in matching_logical(
        "citation-edges.jsonl",{"edge_id":affected_edges}))
    require(unsupported_edges==len(affected_edges) and unresolved-stats["unresolved"]==len(correction["corrected_occurrence_ids"]),
            "Corrected citation evidence and final source counts differ")
    upcoming=[*original[count:],*new];upcoming.sort(key=lambda row:row["depth"])
    require(len({r["work_id"] for r in upcoming})==len({r["task_id"] for r in upcoming})==len(upcoming),"Duplicate or lost continuing task")
    next_id=upcoming[0]["work_id"]
    next_work,=matching_logical("works.jsonl",{"work_id":{next_id}})
    require(next_work["work_key"]==upcoming[0]["work_key"],"Next canonical Work differs from saved cursor")
    admissions={}
    if corrections.get("discovery_paths_pending_independent_support"):
        case,=(r for r in read(VERSION_ADDENDUM)["items"] if r["status"]=="journal_book_endpoint_conflict")
        wid=case["cited_work_id"]
        owner,=(r for r in upcoming if r["work_id"]==wid)
        paths=list(matching_logical("discovery-paths.jsonl",{"work_id":{wid}}))
        ticket="T-R13-IDENT-SMOLENSKY-92"
        review=max(matching_logical("tasks.jsonl",{"task_id":{ticket}}),key=lambda r:r["event_sequence"])
        require(paths and not any(p["source_supported_relation"] for p in paths) and review["task_state"]=="needs_disambiguation"
                and review["normalized_parameters"]["indexed_work_id"]==wid,"Changed admission decision for cited book chapter")
        admissions[wid]=dict(work_key=owner["work_key"],reference_task_id=owner["task_id"],identity_task_id=ticket,
                             version_task_id=case["task_id"],discovery_ids=[p["discovery_id"] for p in paths],
                             historical_edge_id=review["normalized_parameters"]["historical_edge_id"],
                             evidence_report=ENDPOINTS.relative_to(ROOT).as_posix(),
                             status="requires_independent_discovery_evidence_before_reference_search")
    hold,=regression["admission_review"]
    wid=hold["work_id"]
    owner,=(r for r in upcoming if r["work_id"]==wid)
    require(owner["task_id"]==hold["reference_task_id"] and wid not in admissions,"Book admission or queue item differs")
    paths=list(matching_logical("discovery-paths.jsonl",{"work_id":{wid}}))
    task_ids={hold["identity_task_id"],hold["reference_task_id"]}
    last={r["task_id"]:r for r in matching_logical("tasks.jsonl",{"task_id":task_ids})}
    require({p["discovery_id"] for p in paths}=={hold["discovery_id"]} and all(not p["source_supported_relation"] for p in paths)
            and hold["historical_edge_id"] in affected_edges and last.keys()==task_ids
            and all(task["task_state"]=="needs_disambiguation" for task in last.values()),"Book admission correction lacks its evidence")
    admissions[wid]={**hold,"work_key":owner["work_key"],"evidence_report":CHAPTER_REGRESSION.relative_to(ROOT).as_posix(),
                     "status":"requires_independent_discovery_evidence_before_reference_search"}
    manual=[r for r in iter_logical("manual-reviews.jsonl") if r["run_id"]==RUN]
    require(len(manual)==len({r["review_id"] for r in manual}) and len(manual)<=run["budget"]["manual_review_items"],"Manual count differs")
    q={p.stem for p in OUT.glob("Q-RUN13-*.json")}
    require(q=={r["query_id"] for r in iter_logical("queries.jsonl") if r["checkpoint_id"]==CP},"Unregistered request")
    when=stamp();timing=source_timing()
    require(timing["requests"]<=run["budget"]["external_requests"],"Request budget exceeded")
    held_new=sum(row["work_id"] in admissions for row in new)
    report=dict(run_id=RUN,observed_at_utc=when,source_frontier_sha256=run["source_frontier_sha256"],canonical_parents=count,visited=count,
                with_entries=count-len(empty),without_entries=len(empty),positions=dict(positions=sum(sources.values()),**sources),
                canonical_positions=sum(sources.values()),resolved_positions=resolved,unresolved_positions=unresolved,
                positions_reopened_after_registration=unresolved-stats["unresolved"],new_edges_marked_conflicting=unsupported_edges,
                new_works_with_pending_admission=held_new,new_supported_backward_works=stats["new_all_works"]-held_new,
                new_backward_works=stats["new_all_works"],new_backward_edges=stats["new_main_edges"]+gaps["counts"]["recovered_edges"]-unsupported_edges,
                new_registry_edges=stats["new_all_edges"],primary_queue_new_edge_records=stats["new_main_edges"],
                primary_queue_new_edges=stats["new_main_edges"]-unsupported_edges,
                supplementary_new_edges=stats["new_all_edges"]-stats["new_main_edges"]-gaps["counts"]["recovered_edges"],
                new_crossdate_tasks=stats["new_version_tasks"],remaining_original_parents=len(original)-count,next_original_key=original[count]["work_key"],
                next_frontier_count=len(upcoming),next_title=next_work["canonical_title"],next_doi=next_work.get("doi"),
                original_bibliographies_verified_complete=0,no_visible_positions=empty,
                scientific_reviews=dict(gaps=gaps["counts"],entities_and_abstracts=dict(entity_abstract_counts),versions=dict(version_counts),
                                        reference_endpoint_corrections=corrections,book_and_chapter_identities=chapters,
                                        chapter_regression=regression["correction_counts"]),integration=side,source_timing=timing,
                identity_lookup=dict(plans=len(plans),cached_or_canonical_count_within_plans=hits,complete_negative_receipts_reused=negatives,
                                     identifiers_to_lookup_within_plans=lookups,groups=groups),
                manual_review_items=len(manual),canonical_input_hashes=inputs,historical_input_bindings=historical)
    frontier=dict(run_id=RUN,scope_id=run["scope_id"],checkpoint_id=CP,source_frontier=run["source_frontier"],source_frontier_sha256=run["source_frontier_sha256"],
                  canonical_parents=count,canonical_positions=report["canonical_positions"],remaining_original_parents=len(original)-count,
                  next_original_parent=report["next_original_key"],continuing_task_count=len(upcoming),by_depth=dict(Counter(w["depth"] for w in upcoming)),
                  admission_reviews=admissions,worklist=upcoming)
    run.update(status="checkpoint_preparation",checkpoint_commit=run["start_commit_sha"],paid_spend=0,external_requests_used=timing["requests"],
               manual_review_items_used=len(manual),source_accounting=ACCOUNT.relative_to(ROOT).as_posix(),next_backward_frontier=FRONTIER.relative_to(ROOT).as_posix(),
               version_review_file=VERSIONS.relative_to(ROOT).as_posix(),abstract_review_file=GAPS.relative_to(ROOT).as_posix(),canonical_watermark_at_utc=when)
    for p,obj in ((ACCOUNT,report),(FRONTIER,frontier),(STATE,run)):put(p,encode(obj)+b"\n")
    print("Verified parents, source positions, open recursive tasks",count,report["canonical_positions"],len(upcoming),flush=True)


def narrative(study,cp,proofs):
    g=study["scientific_reviews"]["gaps"];v=study["scientific_reviews"]["versions"];a=study["scientific_reviews"]["entities_and_abstracts"]
    state=read(STATE);budget=state["budget"]; counts=cp["counts"]
    pending_versions=state["inherited_version_questions"]-v['original_version_supported']+study['new_crossdate_tasks']
    return f"""# CP-0015 研究进度

本轮从 CP14 保存的《Visuomotor Ataxia》开始。每批 128 篇，证据范围为书目信息、摘要和参考文献列表。

| 阶段 | 本轮成果 | 仍待处理 |
| --- | --- | --- |
| P3 向后书目 | 已登记 {study['canonical_parents']:,} 篇母文献，其中 {study['with_entries']:,} 篇取得条目。共 {study['canonical_positions']:,} 个来源位置，已识别 {study['resolved_positions']:,} 个目标。含继承空项复核，本轮新增 {study['new_backward_works']:,} 篇规范文献及 {study['new_backward_edges']:,} 条去重引用边。 | 新队列有 {study['without_entries']:,} 篇无可归属条目，{study['unresolved_positions']:,} 个位置身份未定。原始队列余 {study['remaining_original_parents']:,} 篇。 |
| P4 版本复核 | 逐项核对 {v['reviewed_items']} 件，支持具体原始版次 {v['original_version_supported']} 件。专项复查另增引文记录 {study['supplementary_new_edges']} 条。 | 本次逐项复核中 {v['still_open']} 件仍未定。向后检索又产生 {study['new_crossdate_tasks']} 条跨日期复核任务，版本队列计算余 {pending_versions:,} 件。 |
| P5 研究主体 | 核对 {a['checked_bylines']} 篇的 {a['checked_byline_positions']} 个署名位置，{a['matched_author_order']} 篇的署名顺序一致。取得 {a['deposited_affiliation_strings']} 条机构字段、{a['deposited_grant_identifiers']} 条资助编号，新增发表时作者与机构关系 {a['new_publication_affiliations']} 条。 | {a['conflicting_author_order']} 篇署名顺序冲突，{a['unmapped_affiliation_strings']} 条机构字段待映射，新确认正式项目归属 {a['new_confirmed_projects']} 项。 |
| P6 主题证据 | 复核 {a['reviewed_abstracts']} 篇摘要，新增达到门禁的判断 {a['new_eligible_assessments']} 项。 | 全库活动评估 {counts['assessments']} 项，已达标 {counts['eligible_claims']} 项，其他事项保留待核实。 |

继承的 310 篇空书目均逐项核对。另查来源的母文献 {g['alternate_lookup_parents']} 篇，取得条目的母文献 {g['recovered_parents']} 篇，来源位置 {g['recovered_positions']} 个，仍无可归属条目的 {g['remaining_empty_parents']} 篇。

Wiltschko 的参考文献第 32、33、77 项分别指向书章、整书和另一篇书章。第 32 项的书目末页为 256，出版登记末页为 254，差异保留待核。三项 DOI 的来源均为 Crossref 指派。[逐位置书目证据](RUN-0013-Wiltschko-chapter-identity.json)

回查先前批次后，{study['positions_reopened_after_registration']} 个已登记位置恢复为待核，{study['new_edges_marked_conflicting']} 条新建边标为冲突。上表新增规范文献中，{study['new_works_with_pending_admission']} 条记录的发现路径仍须核实。续检队列保留原文献键、位置和准入复查工单。[先前批次的书章复查](RUN-0013-chapter-regression.json)

本轮发现 {v.get('reference_endpoint_conflict_tasks_added',0)} 处引用目标冲突。校正所印文献的身份时，原始登记、历史位置和具体待刊稿版次的疑义仍可追溯。[引用目标复查](RUN-0013-version-endpoint-disposition.json) · [版本增补](RUN-0013-version-addendum.json)

昆虫专题的两份摘要分别涉及偏振罗盘与里程计，以及蜜蜂抵达或离开食源时取得的视觉信息。另有一篇范围知觉文献缺少可归属摘要，其发表时署名仍有可核对的书目来源。[昆虫专题资料](RUN-0013-insect-addendum.json) · [发表时机构证据](RUN-0013-affiliation-addendum.json)

## 维护与同步

实际请求 {study['source_timing']['requests']}/{budget['external_requests']} 次，人工复核 {study['manual_review_items']}/{budget['manual_review_items']} 项。Git 发布、工单维护和验收单独记录。全库审计错误 {proofs['cp15-data-audit.json']['error_count']} 项，警告 {proofs['cp15-data-audit.json']['warning_count']} 项。两次独立导出逐文件核对，Windows 上以 Biber 核对完整书目，并以 Chrome 和 Edge 验证离线页面。

身份检索计划内，{study['identity_lookup']['cached_or_canonical_count_within_plans']:,} 个标识命中既有记录或回执，{study['identity_lookup']['identifiers_to_lookup_within_plans']:,} 个进入 {study['identity_lookup']['groups']} 个补查组。标识在每份计划内去重。按实际请求起止时间，不同来源最高有 {study['source_timing']['max_concurrent_provider_requests']} 个请求并行。工单到期维护产生 {counts['run13_deadline_task_events']:,} 条事件、{counts['run13_deadline_field_transitions']:,} 次字段变更。

下一篇为《{study['next_title']}》，游标键为 {study['next_original_key']}。含新发现文献，继续检索队列共 {study['next_frontier_count']:,} 项。P3–P6 均保持开放。

[来源与规范计数](RUN-0013-reference-accounting.json) · [空书目复查](RUN-0013-gap-reviewed.json) · [版本证据](RUN-0013-version-reviews.json) · [续检队列](RUN-0013-next-frontier.json)
"""


if __name__=="__main__":
    freeze()
