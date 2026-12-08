"""Register the recovered historical bibliographies and independently checked P4–P6 evidence."""
from collections import Counter
from copy import deepcopy
import re
from run14_empty_lists import INVENTORY, PARTS
from run14_focal_review import REPORT as FOCAL, register as focal_review
from run14_gap_routes import REPORT as ROUTES
from run14_recursive import CP, RUN
from run14_version_review import REPORT as VERSIONS, register as version_review
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical, matching_logical

REPORT = TEMP/"reports"/(RUN+"-gap-reviewed.json")


def sources():
    patterns=("Q-RUN14-GAP-","Q-RUN14-ID-GAP-","Q-RUN14-FOCAL-","Q-RUN14-P4-")
    return {p for p in OUT.glob("Q-RUN14-*.json") if p.name.startswith(patterns)
            and not p.name.startswith(("Q-RUN14-GAP-ROUTE-","Q-RUN14-ID-GAP-ROUTE-"))}


def prepare():
    inv=read(INVENTORY)["items"]
    rows=[]
    paths={INVENTORY}
    for p in sorted(PARTS.glob("*.json")):
        block=read(p)
        paths.add(p)
        for name,h in block["input_receipts"].items():
            source=ROOT/name
            if digest(source)!=h:
                raise ValueError("Changed individual list review input " + name)
            paths.add(source)
        rows.extend(block["items"])
    if len(inv)!=397 or [o["work_id"] for o in inv]!=[r["work_id"] for r in rows]:
        raise ValueError("Incomplete or reordered inherited gap reconciliation")
    independent=OUT/"Q-RUN14-GAP-NINE-MED-A1.json"
    paths.add(independent)
    routes={r["matched_work_id"]:r for r in read(independent)["records"] if r.get("matched_work_id")}
    full=[]
    for index,(o,r) in enumerate(zip(inv,rows,strict=True),1):
        case=dict(**r,ordinal=index,prior_source_batch=o["source_batch"],review_query_ids=[])
        if r.get("query_id"):
            case["review_query_ids"].append(r["query_id"])
        if not o["matched_openalex"]:
            case["review_query_ids"].append(independent.stem)
        route=routes.get(o["work_id"])
        if route and route["hasReferences"]=="Y":
            files=sorted(OUT.glob("Q-RUN14-GAP-NINE-LIST-EP-"+route["id"]+"-P*-A*.json"))
            selected=[p for p in files if read(p)["status"]=="success"]
            observations=[read(p) for p in selected]
            positions=[x["citedOrder"] for q in observations for x in q["records"]]
            if (not observations or not observations[-1]["page_complete"] or
                    any(q["owners"]!=[{"work_id":o["work_id"],"task_id":o["task_id"]}] for q in observations) or
                    positions!=list(range(1,observations[0]["visible_total"]+1))):
                raise ValueError("Reconcile recovered bibliography pages " + o["work_key"])
            case.update(recovered_parent="MED:"+route["id"], recovered_positions=len(positions),list_query_ids=[p.stem for p in selected])
            case["review_query_ids"].extend(p.stem for p in selected)
            paths.update(files)
        if r["observation"]=="visible_positions_require_attribution":
            raise ValueError("Inspect newly returned individual OpenAlex positions before registration")
        full.append(case)
    counts=dict(inherited_parents=len(rows),individual_list_checks=sum(bool(r["query_id"]) for r in rows),
                reused_individual_receipts=sum(r["acquisition"]=="reused" for r in rows),
                new_individual_lookups=sum(r["acquisition"]=="queried" for r in rows),
                individual_outcomes=dict(Counter(r["observation"] for r in rows)),
                recovered_parents=sum(bool(r.get("recovered_positions")) for r in full),
                recovered_positions=sum(r.get("recovered_positions",0) for r in full),
                still_without_positions=sum(not r.get("recovered_positions") for r in full),
                original_bibliographies_verified_complete=0)
    write(REPORT,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,reviewed_at_utc=stamp(),counts=counts,items=full,
                      input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in paths}))
    print(counts,flush=True)


def inputs():
    report=read(REPORT)
    paths={REPORT,FOCAL,VERSIONS}
    for p in tuple(paths):
        for n,h in read(p)["input_receipts"].items():
            if digest(ROOT/n)!=h:
                raise ValueError("Changed supplementary evidence "+n)
            paths.add(ROOT/n)
    return recovered_rows(report["items"]), paths, sources()


def recovered_rows(items):
    inventory={o["work_id"]:o for o in read(INVENTORY)["items"]}
    data=[]
    for row in items:
        if not row.get("recovered_positions"):
            continue
        owner={**inventory[row["work_id"]],"epmc":row["recovered_parent"]}
        pages=[]
        observations=[]
        for qid in row["list_query_ids"]:
            q=read(OUT/(qid+".json"));records=q["records"]
            pages.append((q,"indexed_bibliography",records,owner["epmc"],[int(x["citedOrder"]) for x in records]))
            observations.append(dict(source_id=q["source_id"],query_id=qid,status=q["status"],available=True,
                                     source_reconciled=q["page_complete"],source_declared=q["visible_total"],rows=len(records)))
        prior=dict(queue_position=row["ordinal"],sources=observations)
        data.append((owner,prior,dict(excluded_parent_identities=[]),set(row["list_query_ids"]),pages))
    return data


def merge_coverage(ledger, coverage):
    ids={r["work_id"] for r in coverage}
    saved={r["work_id"]:r for r in iter_logical("reference-coverage.jsonl") if r["work_id"] in ids}
    if ids!=saved.keys():
        raise ValueError("Missing original empty coverage")
    for wid,old in saved.items():
        new=ledger.adds["reference-coverage"].pop(wid)
        if old["distinct_resolved_works"] or any(v["returned_positions"] for v in old["indexed_sources"].values()):
            raise ValueError("Historical bibliography has changed")
        merged=deepcopy(old["indexed_sources"])
        for source,stat in new["indexed_sources"].items():
            stat["queries"]=list(dict.fromkeys([*merged.get(source,{}).get("queries",[]),*stat["queries"]]))
            merged[source]=stat
        new["indexed_sources"]=merged
        new["coverage_note"]="保留历史空结果及其来源，另以可归属的 Europe PMC 分页书目登记位置。原始书目完整性仍待核实。"
        ledger.modify("reference-coverage",old,new)
def register(ledger, coverage):
    merge_coverage(ledger,coverage)
    oldrows={r["work_id"]:r for r in read(REPORT)["items"]}
    taskids={r["task_id"] for r in oldrows.values()}
    ledger.latest.update({t["task_id"]:t for t in matching_logical("tasks.jsonl",{"task_id":taskids})})
    for wid,r in oldrows.items():
        old=ledger.latest[r["task_id"]]
        current=ledger.adds["tasks"].get(r["task_id"],old)
        reason=("独立目录提供可归属的分页书目，继续复核条目身份与原始书目覆盖。" if wid in ids else
                "现有逐篇书目或替代目录仍未提供可归属此版本的条目，保留其他来源复查。")
        event=ledger.task(r["task_id"],wid,"references",reason,current["task_state"],r["review_query_ids"])
        event["normalized_parameters"]["cp15_empty_review"]=REPORT.relative_to(ROOT).as_posix()
        if any(old.get(k)!=event.get(k) for k in ("unknown_since_utc","deadline_at_utc")):
            raise ValueError("Original reference task clock changed")
    return dict(gaps=read(REPORT)["counts"],recovered_coverage=coverage,
                versions=version_review(ledger),entities_and_abstracts=focal_review(ledger))


def route_inputs():
    report=read(ROUTES);paths={ROUTES}
    ordinal={o["work_id"]:i for i,o in enumerate(read(INVENTORY)["items"],1)}
    base_recoveries={o["work_id"] for o in read(REPORT)["items"] if o.get("recovered_positions")}
    if base_recoveries & {o["work_id"] for o in report["items"]}:
        raise ValueError("Duplicate alternative routes")
    for name,h in report["input_receipts"].items():
        if digest(ROOT/name)!=h:
            raise ValueError("Changed alternate route evidence")
        paths.add(ROOT/name)
    lookups={p for p in OUT.glob("Q-RUN14-*.json") if p.name.startswith(("Q-RUN14-GAP-ROUTE-","Q-RUN14-ID-GAP-ROUTE-"))}
    return recovered_rows([dict(**r,ordinal=ordinal[r["work_id"]]) for r in report["items"]]),paths,lookups


def register_routes(ledger,coverage):
    merge_coverage(ledger,coverage)
    report=read(ROUTES)
    tids={r["task_id"] for r in report["items"]}
    ledger.latest.update({t["task_id"]:t for t in matching_logical("tasks.jsonl",{"task_id":tids})})
    for r in report["items"]:
        tid=r["task_id"];t=ledger.adds["tasks"].get(tid,ledger.latest[tid])
        reason=("已匹配替代书目并取得分页条目，继续核对引用身份。" if r["recovered_positions"] else "已检查替代书目标识，继续保留其他来源复查。")
        event=ledger.task(tid,r["work_id"],"references",reason,t["task_state"],[r["catalogue_query"],*r["list_query_ids"]])
        event["normalized_parameters"]["alternative_med_route"]=ROUTES.relative_to(ROOT).as_posix()
    return dict(counts=report["counts"],coverage=coverage)


if __name__=="__main__":
    prepare()
