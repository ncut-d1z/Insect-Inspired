"""Bind incremental CP14 insect visual-navigation abstracts to an explicit, source-reviewed baseline."""
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256

from run10_reference_records import doi, identifiers, token
from run11_source_limits import private_directory
from run13_gap_insect_source import FRONTIER
from run13_gap_review import checked_name
from run13_gap_search import CP, RUN
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical, matching_logical

REPORT=TEMP/"reports/RUN-0013-insect-addendum.json"
BASELINE=TEMP/"reports/RUN-0012-insect-odometry-reviews.json"
PRIMARY="Q-RUN13-INSECT-DIRECT-A1"
NOTES={
    "12490263": dict(
        sha256="0bdec4155ce6c1cedd52d1748b696116c35384fdebe0389d22dfb7a76ae774a1",
        summary_zh="该综述将昆虫路径积分分为航向和行程两部分。摘要归纳了直翅目昆虫处理天空偏振光的三个神经层次，并将蜜蜂飞行里程估计与光流相联系。作者提出沙漠蚁很可能依靠本体感觉，脑内中央复合体神经元可能参与罗盘输出。",
        material="直翅目昆虫偏振罗盘、蜜蜂及沙漠蚁里程系统的综述",task="比较路径积分的方向与距离线索",
        signals="天空偏振光、飞行光流、本体感觉",topic_candidates=["L06","L08"],
        comparison="CP14 的侧向光流通道实验与腹侧图案操控实验报告不同结果，比较须保留视野位置、步行条件和物种。此综述把蜜蜂与沙漠蚁的多种感觉路径放在一起讨论。",
        baseline_sources=["MED:10708632","10.1007/bf00243395","MED:9320443"],
        boundary="中央复合体输出及沙漠蚁本体感觉在摘要中使用推测性措辞。综述未提供新实验的尺度真值、样本分布或跨环境轨迹对照。"),
    "9317749": dict(
        sha256="d4b26ed6032bea078974b1b5905e1c507a20ba06273c5c38af49a1b7bf1082e9",
        summary_zh="作者回顾蜜蜂在自由飞行中定位目标的多项行为研究。摘要报告蜜蜂利用自身运动引起的图像变化获取深度信息。到达食源时，蜜蜂可经学习调整飞行行为；离开食源时则表现出较固定的先天飞行模式。作者推测离开时的模式可能专门用于获取深度信息。",
        material="自由飞行的蜜蜂",task="抵达和离开食源时定位目标",signals="自身运动引起的图像运动及深度信息",
        topic_candidates=["L01","L08"],comparison="CP14 已记录熊蜂离巢学习飞行中的残余头部旋转与近巢视差。此文提供蜜蜂抵达及离开食源时的不同取景行为，邻近目标、行为阶段和蜂种均有区别。",
        baseline_sources=["MED:25079890"],boundary="摘要回顾作者此前的行为研究，未给出样本数、深度误差、尺度标定或手段间数量比较。主动深度取样的线索保留为摘要证据。")
}


def input_queries():
    return set(OUT.glob("Q-RUN13-INSECT-DIRECT*.json"))


def prepare():
    if REPORT.exists():return
    paths=input_queries();qs={p.stem:read(p) for p in paths}
    primary=qs[PRIMARY];digestpath=OUT/(PRIMARY+".json")
    alternates=[q for k,q in qs.items() if "-RANGE-" in k]
    if len(alternates)!=2 or any(q["status"]!="success" for q in alternates):raise ValueError("Alternative abstract queries need reconciliation")
    if any(r.get("abstract_sha256") for q in alternates for r in q["records"]):raise ValueError("Review an additional recovered insect abstract")
    texts=read(private_directory(RUN)/"gap-direct-insect-abstracts.json")
    if set(texts)!=set(NOTES):raise ValueError("Actual insect abstracts differ")
    baseline={r["source_identifier"]:r for r in read(BASELINE)["items"]}
    rows=primary["records"];wanted={r["work_id"] for r in rows}
    works={w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in wanted}
    version=defaultdict(list)
    for v in iter_logical("versions.jsonl"):
        if v["work_id"] not in wanted:continue
        r=next(r for r in rows if r["work_id"]==v["work_id"])
        req={"MED:"+r["id"]}
        if works[v["work_id"]].get("doi"):req.add(doi(works[v["work_id"]]["doi"]))
        if req.issubset(identifiers(v)):version[v["work_id"]].append(v["version_id"])
    inputs={p.relative_to(ROOT).as_posix():digest(p) for p in (BASELINE,FRONTIER,*paths)}
    items=[]
    for r in rows:
        wid=r["work_id"];w=works[wid];pmid=r["id"];note=NOTES.get(pmid)
        if not w["discovery_path"] or w["abstract_items"] or len(version[wid])!=1:raise ValueError("Historical abstract/version not reconciled "+wid)
        checked=len(w["authors"])==len(r["authors"]) and all(checked_name(a,b["lastName"]) for a,b in zip(w["authors"],r["authors"]))
        if note:
            if sha256(texts[pmid].encode()).hexdigest()!=note["sha256"] or note["sha256"]!=r.get("abstract_sha256"):raise ValueError("Published abstract fingerprint changed")
            anchors=[dict(work_id=baseline[k]["work_id"],source_identifier=k,query_id=baseline[k]["query_id"],
                    abstract_sha256=baseline[k]["abstract_sha256"]) for k in note["baseline_sources"]]
        else:anchors=[]
        queries=[PRIMARY]+([q["query_id"] for q in alternates] if not note else [])
        items.append(dict(work_id=wid,work_key=w["work_key"],version_id=version[wid][0],pmid=pmid,doi=doi(r.get("doi")) or None,
            title=r["title"],source_receipt=digestpath.relative_to(ROOT).as_posix(),source_receipt_sha256=digest(digestpath),query_ids=queries,
            byline=[a.get("fullName") for a in r["authors"]],byline_order_matches=checked,
            publication_affiliations=[{"source_byline":a["fullName"],"affiliation":aff} for a in r["authors"] for aff in a.get("affiliations",[])],
            review=note,baseline_items=anchors,remaining="摘要证据仍不足以通过主题验收门禁。" if note else "所查书目来源未返回可核实摘要，待查其他书目依据。"))
    counts=dict(checked_insect_parents=len(items),reviewed_abstracts=sum(bool(r["review"]) for r in items),
        still_without_abstract=sum(not r["review"] for r in items),checked_bylines=len(items),matched_author_order=sum(r["byline_order_matches"] for r in items),
        checked_byline_positions=sum(len(r["byline"]) for r in items),deposited_affiliation_strings=sum(len(r["publication_affiliations"]) for r in items),
        new_confirmed_projects=0,new_eligible_assessments=0,external_queries=len(paths),manual_reviews=len(items))
    write(REPORT,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,reviewed_at_utc=stamp(),counts=counts,items=items,input_receipts=inputs))
    print(counts,flush=True)


def register(ledger, *, report_path=REPORT, primary=PRIMARY, run_id=RUN, id_prefix="R13"):
    from integrate_run10_references import source
    report=read(report_path);label=report_path.relative_to(ROOT).as_posix()
    for rel,h in report["input_receipts"].items():
        p=ROOT/rel
        if digest(p)!=h:raise ValueError("Insect review input changed "+rel)
        ledger.input_paths.add(p)
    ledger.input_paths.add(report_path)
    target={r["work_id"]:r for r in report["items"]}
    works={w["work_id"]:w for w in iter_logical("works.jsonl") if w["work_id"] in target}
    dims=("authors","affiliations_projects","abstract","assessment")
    tids={"T-"+dim+"-"+wid for wid in target for dim in dims}
    for t in matching_logical("tasks.jsonl", {"task_id":tids}):
        ledger.latest[t["task_id"]]=t
    for wid,r in target.items():
        primary_query=r.get("primary",primary)
        q=read(OUT/(primary_query+".json"))
        old=works[wid];cur=ledger.changes["works"].get(wid,(old,old))[1];w=deepcopy(cur)
        if w["abstract_items"]:raise ValueError("Abstract Work changed "+wid)
        note=r["review"];rid="MR-"+id_prefix+"-INSECT-"+token(wid)
        for dim in dims:
            tid="T-"+dim+"-"+wid
            if tid not in ledger.latest:raise ValueError("Inherited task missing "+tid)
            state=w["dimension_status"][dim]
            if dim=="abstract" and not note:reason=r["remaining"]
            elif dim=="assessment" and not note:continue
            elif dim in ("abstract","assessment"):
                reason=note["boundary"]
                if state in ("pending","restricted","retryable_error"):state="partial"
            elif dim=="authors":
                reason="发表时署名顺序已逐位核对。" if r["byline_order_matches"] else "现有署名表示与出版书目记录未完全对应，继续独立身份复核。"
            else:
                if not r["publication_affiliations"]:continue
                reason="保留署名机构书目字符串，正式机构及项目身份继续核验。"
                if state in ("pending","restricted","retryable_error"):state="partial"
            queries=[primary_query]
            if dim=="abstract":
                queries=r["query_ids"]
            elif dim in ("authors","affiliations_projects"):
                queries=r.get("byline_query_ids",queries)
            event=ledger.task(tid,wid,dim,reason,state,queries)
            event["supporting_record_ids"].append(rid)
            event["normalized_parameters"]["insect_vision_addendum"]=label
            if r.get("pmid"):
                event["normalized_parameters"]["publication_pmid"]=r["pmid"]
            w["dimension_status"][dim]=state
        if note:
            identifier=r.get("abstract_source_identifier") or "MED:"+r["pmid"]
            src=source(q,identifier,"Published abstract",note["boundary"])
            w["abstract_items"].append(dict(status="chinese_summary_from_abstract",text=note["summary_zh"],source=src,
                version_id=r["version_id"],license="Original Chinese summary; source abstract not reproduced.",summarizer="Codex 摘要复核",
                date=report["reviewed_at_utc"][:10],source_language="en",verification_status="source_supported"))
            w.update(abstract_status="chinese_summary_from_abstract",abstract_source=src)
        if w!=cur:ledger.modify("works",old,w);ledger.works[wid]=w
        ledger.add("manual-reviews",dict(review_id=rid,run_id=run_id,review_type="insect_published_abstract_and_byline" if note else "insect_bibliographic_metadata",
            entity_id=wid,reviewer="Codex 昆虫视觉书目复核",recorded_at_utc=report["reviewed_at_utc"],artifact=label,notes=r["remaining"]))
    return report["counts"]


if __name__=="__main__":prepare()
