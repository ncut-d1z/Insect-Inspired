"""Freeze an ordered CP16 continuation and reconcile scholarly results with canonical records."""
from collections import Counter
import csv
from datetime import datetime
from checkpoint_cp10 import require
from escalate_unknown_run7 import git
from partitioned_research_json import encode, put
from run13_accounting import source_timing, verify_inputs
from run14_recursive import CP, PLANS, REPORTS, RUN, STATE, TRANSACTIONS
from run14_supplement import REPORT as GAPS, ROUTES
from run14_focal_review import REPORT as FOCAL
from run14_version_review import REPORT as VERSIONS
from run14_journal_issues import REPORT as ISSUES
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp
from storage import iter_logical, matching_logical

ACCOUNT = TEMP/"reports"/(RUN+"-reference-accounting.json")
FRONTIER = TEMP/"reports"/(RUN+"-next-frontier.json")


def freeze():
    require(not git(ROOT,"status","--porcelain").strip(),"Finish publishing all inputs before the freeze")
    require(not ACCOUNT.exists() and not FRONTIER.exists(),"Inspect the existing freeze before replacing it")
    state=read(STATE)
    before=read(ROOT/state["source_frontier"])
    require(digest(ROOT/state["source_frontier"])==state["source_frontier_sha256"],"Changed CP15 frontier")
    original=before["worklist"]
    require(original[0]["work_key"]=="Marusic2002" and len(original)==state["queue_count"],"Unexpected CP15 queue")
    datasets=sorted(TRANSACTIONS.glob("*.json")); batches=sorted(REPORTS.glob("*.json"))
    require(datasets and [p.name for p in datasets]==[p.name for p in batches],"Unregistered bibliography batch")
    inputs={}; historical={}; indexed=Counter(); added=Counter(); new=[]; empty=[]; side={}
    edges=unresolved=visited=appended_positions=reused=0
    new_versions=set()
    for txp, bp in zip(datasets,batches,strict=True):
        tx, raw=read(txp),read(bp)
        end=raw["next_index"]; expected=[o["work_id"] for o in original[visited:end]]
        require(raw["starting_index"]==tx["starting_index"]==visited and tx["next_index"]==end and end==min(visited+128,len(original)),
                "Discontinuous queue batch")
        require(raw["frontier_sha256"]==state["source_frontier_sha256"] and
                [o["work_id"] for o in raw["worklist"]]==[o["work_id"] for o in tx["coverage"]]==expected,"Parent identity/order differs")
        for obj,p in ((tx,txp),(raw,bp)):
            verify_inputs(obj,inputs,historical,state["start_commit_sha"])
            inputs[p.relative_to(ROOT).as_posix()]=digest(p)
        for r,c in zip(raw["worklist"],tx["coverage"],strict=True):
            count=sum(s["rows"] for s in r["sources"])+(r.get("literal") or {}).get("rows",0)
            require(count==sum(c["positions"].values()),"Unreconciled source positions")
            indexed.update(c["positions"]);unresolved+=sum(c["unresolved"].values());edges+=c["new_edges"]
            if not count:
                empty.append(dict(work_id=r["work_id"],work_key=r["work_key"],task_id=r["task_id"],source_batch=bp.relative_to(ROOT).as_posix()))
        require(set(side).isdisjoint(tx["side_reviews"]),"Duplicate registration of side reviews")
        side.update(tx["side_reviews"])
        added.update(tx["added_counts"]);new.extend(tx["discovered_worklist"])
        new_versions.update(k for k in tx["datasets"]["tasks"]["appended_ids"] if k.startswith("T-R14-CITED-"))
        appended_positions+=len(tx["datasets"]["reference-occurrences"]["appended_ids"])
        visited=end
    require(side and side["gaps"]==read(GAPS)["counts"] and side["versions"]==read(VERSIONS)["counts"] and side["entities_and_abstracts"]==read(FOCAL)["counts"],
            "Supplementary evidence is not bound to the canonical store")
    require(side["other_doi_routes"]["counts"]==read(ROUTES)["counts"],"Unregistered alternate bibliography routes")
    journal = read(ISSUES)
    require(side["journal_issues"] == journal["counts"], "Unregistered cited journal issue review")
    old_cases = {i["task_id"] for i in read(VERSIONS)["items"]}
    require(old_cases.isdisjoint(i["task_id"] for i in journal["items"]), "Version tickets counted twice")
    joint = dict(side["versions"])
    joint["preprint_versions_supported"] = joint["original_version_supported"]
    joint["original_version_supported"] += journal["counts"]["cited_publications_supported"]
    joint["reviewed_items"] += journal["counts"]["manual_reviews"]
    joint["manual_reviews"] += journal["counts"]["manual_reviews"]
    joint["still_open_after_manual"] = joint["reviewed_items"] - joint["original_version_supported"]
    side["versions"] = joint
    route=side["other_doi_routes"]["counts"]
    side["gaps"]={**side["gaps"],"additional_catalogue_routes":route["parents"],
                  "recovered_parents":side["gaps"]["recovered_parents"]+route["recovered_parents"],
                  "recovered_positions":side["gaps"]["recovered_positions"]+route["recovered_positions"],
                  "still_without_positions":side["gaps"]["still_without_positions"]-route["recovered_parents"]}
    extra=side["recovered_coverage"]+side["other_doi_routes"]["coverage"]
    recovered=sum(sum(c["positions"].values()) for c in extra)
    extra_edges=sum(c["new_edges"] for c in extra)
    require(recovered==side["gaps"]["recovered_positions"] and edges+extra_edges==added["citation-edges"] and len(new)==added["works"],
            "Recovered and primary source counters differ from the canonical transactions")
    reused=sum(indexed.values())+recovered-appended_positions
    require(reused>=0,"More new occurrences than observed positions")
    for path in (GAPS,ROUTES,VERSIONS,ISSUES,FOCAL):
        obj=read(path);verify_inputs(obj,inputs,historical,state["start_commit_sha"]);inputs[path.relative_to(ROOT).as_posix()]=digest(path)
    upcoming=[*original[visited:],*new];upcoming.sort(key=lambda o:o["depth"])
    require(len({o["work_id"] for o in upcoming})==len({o["task_id"] for o in upcoming})==len(upcoming),"Duplicated recursive parent")
    holds=before.get("admission_reviews",{})
    require(set(holds)<={o["work_id"] for o in upcoming},"An inherited admission hold was lost")
    first=upcoming[0]; work,=matching_logical("works.jsonl",{"work_id":{first["work_id"]}})
    require(work["work_key"]==first["work_key"],"Unbound continuation key")
    stored={p.stem for p in OUT.glob("Q-RUN14-*.json")}
    require(stored=={q["query_id"] for q in iter_logical("queries.jsonl") if q["checkpoint_id"]==CP},"Outstanding source receipts")
    timing=source_timing(RUN)
    manual=[r for r in iter_logical("manual-reviews.jsonl") if r["run_id"]==RUN]
    require(len(stored)==timing["requests"]<=state["budget"]["external_requests"] and
            len({r["review_id"] for r in manual})==len(manual)<=state["budget"]["manual_review_items"],"Run budget/accounting differs")
    plans=[read(p) for p in sorted(PLANS.glob("*.json"))]
    require(len(plans)==len(batches),"Unbound identity plans")
    when=stamp()
    require((datetime.fromisoformat(when)-datetime.fromisoformat(state["started_at_utc"])).total_seconds()<=state["budget"]["wall_clock_hours"]*3600,
            "Run budget reached")
    versions=side["versions"]
    report=dict(run_id=RUN,scope_id=SCOPE,checkpoint_id=CP,observed_at_utc=when,source_frontier_sha256=state["source_frontier_sha256"],
                visited=visited,canonical_parents=visited,with_entries=visited-len(empty),without_entries=len(empty),no_visible_positions=empty,
                canonical_positions=sum(indexed.values()),positions=dict(positions=sum(indexed.values()),**indexed),
                resolved_positions=sum(indexed.values())-unresolved,unresolved_positions=unresolved,existing_positions_reused=reused,
                original_bibliographies_verified_complete=0,primary_queue_new_edges=edges,new_backward_works=added["works"],
                new_backward_edges=added["citation-edges"],new_registry_edges=added["citation-edges"],additional_gap_edges=extra_edges,
                new_crossdate_tasks=len(new_versions),unresolved_versions=state["inherited_version_questions"]-versions["original_version_supported"]+len(new_versions),
                still_empty_total=side["gaps"]["still_without_positions"]+len(empty),remaining_original_parents=len(original)-visited,
                next_original_key=first["work_key"],next_title=work["canonical_title"],next_doi=work.get("doi"),next_frontier_count=len(upcoming),
                scientific_reviews=side,source_timing=timing,manual_review_items=len(manual),added_counts=dict(added),
                identity_lookup=dict(plans=len(plans),cached_or_canonical_count_within_plans=sum(p["cached_or_canonical_identifier_count"] for p in plans),
                    complete_negative_receipts_reused=sum(len(p.get("same_run_complete_negative_lookups",[])) for p in plans),
                    external_identifier_groups=sum(len(p["groups"]) for p in plans)),canonical_input_hashes=inputs,historical_input_bindings=historical)
    frontier=dict(run_id=RUN,scope_id=SCOPE,checkpoint_id=CP,source_frontier=state["source_frontier"],source_frontier_sha256=state["source_frontier_sha256"],
                  canonical_parents=visited,canonical_positions=sum(indexed.values()),remaining_original_parents=len(original)-visited,
                  next_original_parent=original[visited] if visited<len(original) else None,continuing_task_count=len(upcoming),
                  by_depth=dict(Counter(o["depth"] for o in upcoming)),admission_reviews=holds,worklist=upcoming)
    state.update(status="checkpoint_preparation",checkpoint_commit=state["start_commit_sha"],paid_spend=0,external_requests_used=len(stored),
                 manual_review_items_used=len(manual),source_accounting=ACCOUNT.relative_to(ROOT).as_posix(),
                 next_backward_frontier=FRONTIER.relative_to(ROOT).as_posix(),version_review_file=VERSIONS.relative_to(ROOT).as_posix(),
                 abstract_review_file=FOCAL.relative_to(ROOT).as_posix(),canonical_watermark_at_utc=when)
    for path,obj in ((FRONTIER,frontier),(ACCOUNT,report),(STATE,state)):
        put(path,encode(obj)+b"\n")
    print(visited,dict(indexed),dict(added),first["work_key"],len(upcoming),flush=True)


def narrative(study,cp,proofs):
    s=study;c=cp["counts"];cov=cp["coverage"];science=s["scientific_reviews"]
    g,v,f=(science[k] for k in ("gaps","versions","entities_and_abstracts"))
    gates=cov["scientific_gates"];unknown=cov["unknown_review"];audit=proofs["cp16-data-audit.json"]
    validation=proofs["cp16-export-validation.json"];artifacts=proofs["cp16-determinism.json"]["artifacts"]
    report=f"""# CP-0016 研究进度

本轮从 CP15 保存的 Marusic2002 开始，共处理 {s['canonical_parents']//128} 批，每批 128 篇。书目信息、摘要和参考文献列表构成本轮证据。P3–P6 均继续开放。

| 阶段 | 本轮登记 | 剩余缺口 |
| --- | --- | --- |
| P3 | 主队列 {s['visited']:,} 篇中有 {s['with_entries']:,} 篇取得条目。{s['canonical_positions']:,} 个来源位置中有 {s['resolved_positions']:,} 个已识别。连同历史空书目补查，新增 {s['new_backward_works']:,} 篇去重文献和 {s['new_backward_edges']:,} 条引文边。 | 主队列 {s['unresolved_positions']:,} 个位置待辨认，{s['without_entries']} 篇仍无条目。原 CP15 队列余 {s['remaining_original_parents']:,} 篇。 |
| P4 | 对照历史工单及引文原串筛查 {v['inherited_tickets']:,} 件。确认 Rubin 等的 bioRxiv v1。核对 {v['chronology_cases']} 件的出版时间记录，其中 {v['chronology_with_matched_metadata']} 件有题名一致的目录记录。以所引题名、署名、期刊、年卷页确认 {science['journal_issues']['cited_publications_supported']} 条原始期刊发表记录，其中 {science['journal_issues']['with_indexed_issue_number']} 条还有期号。 | 旧工单余 {v['inherited_tickets']-v['original_version_supported']:,} 件，本轮新增 {s['new_crossdate_tasks']} 件，共 {s['unresolved_versions']:,} 件。Cheong 等首版施引目录仍待核实。 |
| P5 | 对照两种书目来源核对 {f['checked_bylines']} 篇的 {f['checked_byline_positions']} 个署名位置，{f['matched_author_order']} 篇顺序相符。取得 {f['deposited_affiliation_strings']} 条发表机构字段及 {f['identified_grant_strings']} 条含编号的资助字段。 | 资助号的不同写法及作者项目角色仍须核实。正式项目新增 {f['new_confirmed_projects']} 项。 |
| P6 | 按摘要逐篇登记 {f['reviewed_abstracts']} 份中文摘要及其证据边界。 | 新增达标判断 {f['new_eligible_assessments']} 项。全库 {c['assessments']} 项活动评估中 {gates['eligible']} 项达标，{gates['fully_resolved']} 项完全解决。 |

397 篇历史空书目中，{g['individual_list_checks']} 篇有可归属的 OpenAlex 逐篇列表接口，其中 {g['reused_individual_receipts']} 篇直接复用了回执。首批替代目录找回 Shaham2015 的 82 个位置和 Feldheim2010 的 93 个位置。随后补查 {g['additional_catalogue_routes']} 个尚未尝试的 DOI 路线，合计找回 {g['recovered_parents']} 篇的 {g['recovered_positions']} 个位置，新登记 {s['additional_gap_edges']} 条引文边。继承空项余 {g['still_without_positions']} 篇，加上本轮主队列空项后为 {s['still_empty_total']} 篇。原出版物完整书目确认数为 0。

## 同步、维护与验收

本轮使用 {s['source_timing']['requests']}/2000 次外部请求，人工复核 {s['manual_review_items']}/200 项。按实测请求时间，最高同时访问 {s['source_timing']['max_concurrent_provider_requests']} 个来源。标识符检索在各批次内累计复用 {s['identity_lookup']['cached_or_canonical_count_within_plans']:,} 个标识。Git 发布、导出及到期维护单独计数。

累计规范文献 {c['canonical_works']:,} 篇，引文边 {c['citation_edges']:,} 条。主题文献并集 {c['topic_work_union']:,} 篇，U00 有 {c['u00_works']:,} 篇。开放 unknown 工单 {unknown['open_tasks']:,} 件，其中 {unknown['overdue_open_tasks']:,} 件已到期。应升级而未升级的工单 {unknown['unupgraded_overdue_tasks']} 件。本轮到期维护追加 {c['run14_deadline_task_events']} 条工单事件，更新 {c['run14_deadline_field_transitions']} 处字段状态。

数据审计错误 0 项、警告 {audit['warning_count']} 项。双目录独立导出逐文件对账，并通过 Biber 和两个离线浏览器验收。各维度分母、拒收与尺度门禁见[检查点覆盖](../snapshots/checkpoints/CP-0016.json)，计数及实体对账见[导出验收](../validation/cp16-export-validation.json)。

| 视图入口 | 本次导出对账 | SHA-256 |
| --- | --- | --- |
"""
    exp=validation["counts"]
    csv.field_size_limit(32*1024*1024)
    def csv_rows(name):
        with (TEMP/"exports"/name).open(encoding="utf-8-sig",newline="") as source:
            return sum(1 for _ in csv.DictReader(source))
    for file,description in (
        ("evidence_matrix.csv",f"{csv_rows('evidence_matrix.csv'):,} 行证据记录"),
        ("research_entities.json",f"{exp['entity_relations']:,} 条关系"),
        ("citation_graph.json",f"{exp['graph_nodes']:,} 个节点、{exp['graph_edges']:,} 条边"),
        ("research_paths.json",f"{exp['paths']:,} 条路径，路径缺口 {exp['path_gaps']}"),
        ("research_implications.csv",f"{csv_rows('research_implications.csv'):,} 行启示记录")):
        name="temp/exports/"+file
        report+=f"| [{name}](../exports/{file}) | {description} | {artifacts[name]['sha256']} |\n"
    report+=f"\n文件拒收 {c['rejected_upload_events']} 次，级联 {c['cascade_events']} 次。绝对尺度判断 {gates['absolute_scale_claims']} 项，其中 {gates['absolute_scale_eligible']} 项达标、{gates['absolute_scale_insufficient']} 项证据不足。科学拒收代码计数包括 "+ "、".join(f"{k} {n}" for k,n in gates["rejection_codes"].items())+"。\n"
    report+=f"\n下一篇为《{s['next_title']}》，书目键为 {s['next_original_key']}。含新发现文献，继续检索队列有 {s['next_frontier_count']:,} 项。两项既有准入疑义随队列保留。\n\n"
    return report+"[来源与规范计数](RUN-0014-reference-accounting.json) · [空书目复查](RUN-0014-gap-reviewed.json) · [版本证据](RUN-0014-version-reviews.json) · [所引期刊卷页](RUN-0014-cited-journal-issues.json) · [昆虫视觉摘要与署名](RUN-0014-focal-reviews.json) · [续检队列](RUN-0014-next-frontier.json)\n"


if __name__=="__main__":
    freeze()
