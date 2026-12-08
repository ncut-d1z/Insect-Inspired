"""Connect an explicit publication byline to existing, independently identified Person and Organization records."""
from copy import deepcopy
from hashlib import sha256
import json
import subprocess

from run10_reference_records import identifiers, norm, token
from run13_gap_review import REPORT as GAP_REVIEW
from run13_insect_addendum import REPORT as INSECT_REVIEW, PRIMARY
from run13_gap_search import CP, RUN
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical

REPORT=TEMP/"reports/RUN-0013-affiliation-addendum.json"
BASE="501ec853c28eae5d7f366d1785c8c2dbd4d52167"
AUTHOR_RECEIPT="Q-RUN11-ID-OA-1eb4be753533d9c34a98-A1"
ROR_RECEIPT="Q-RUN12-P5-ROR-22036184-A1"
PERSON="P-R606f0ab9291a89a4"
ORG="ORG-000009"
ROR="https://ror.org/019wvm592"
ORCID="0000-0002-2875-4985"
WORK="W-R11-c128df83f3d83042a4eb"
ready_for_canonical=True

GAPS={
    "11911114":"书目仅列大学生理实验室与城市 Oxford；现有不同单位含 Oxford 的记录不能指定该发文单位。",
    "12116993":"现有机构库未找到 University of Maine 的明确实体，Crossref 与 MED 另有作者排序冲突。",
    "8836213":"现有记录有不同 St Andrews 实验室与院系；尚缺与所署 School of Psychology 对应的明确机构。",
    "1342385":"MRC 运动与平衡单元及国家神经病学医院的发文串未定位到明确的既有机构实体。",
    "2754477":"所署 Cleveland Veterans Administration Medical Center 的机构身份尚未与既有机构实体核实。",
    "12490263":"苏黎世同一地址有两条近似机构记录，其中一条带神经生物学分部。尚无足够依据选定唯一机构。"
}


def input_queries():
    return set()


def at_baseline(dataset, keys=()):
    manifest=json.loads(subprocess.check_output(["git","show",BASE+":temp/partitions/manifest.json"],cwd=ROOT))["datasets"]
    parts=manifest.get(dataset+".jsonl",{}).get("parts",[])
    paths={"temp/"+p["path"].replace(chr(92),"/"):p for p in parts}
    if not parts:paths={"temp/"+dataset+".jsonl":None}
    if keys:
        options=[a for key in keys for a in ("-e",key)]
        lines=subprocess.check_output(["git","grep","-l","-F",*options,BASE,"--","temp/"+dataset+".jsonl","temp/partitions/"+dataset+"/*.jsonl"],cwd=ROOT)
        found={s.split(":",1)[1] for s in lines.decode().splitlines()}
        paths={k:v for k,v in paths.items() if k in found}
    for rel,p in paths.items():
        data=subprocess.check_output(["git","show",BASE+":"+rel],cwd=ROOT)
        if p and sha256(data).hexdigest()!=p["sha256"]:raise ValueError("Historical dataset digest differs "+rel)
        for line in data.splitlines():
            if not keys or any(key.encode() in line for key in keys):yield json.loads(line)


def prepare():
    if REPORT.exists():return
    reports=[read(GAP_REVIEW),read(INSECT_REVIEW)]
    reviewed=[*reports[0]["focused_reviews"],*reports[1]["items"]]
    orgs=list(at_baseline("organizations"))
    q=read(OUT/(PRIMARY+".json"));oq=read(OUT/(ROR_RECEIPT+".json"));aq=read(OUT/(AUTHOR_RECEIPT+".json"))
    source_row,=[r for r in q["records"] if r["id"]=="8420547"];by,=source_row["authors"]
    prior,=[r for r in aq["records"] if r.get("openalex")=="W201683192"]; prior_by,=prior["authors"]
    work,=[r for r in at_baseline("works",[WORK]) if r["work_id"]==WORK]
    person,=[r for r in at_baseline("authors",[PERSON]) if r["person_id"]==PERSON]
    v,=[r for r in at_baseline("versions",[WORK]) if r["work_id"]==WORK and {"MED:8420547","W201683192"}.issubset(identifiers(r))]
    author,=work["authors"];registry,=[r for r in oq["records"] if r["source_identifier"]==ROR and r.get("chosen")]
    names={n["value"] for n in registry["names"] if "ror_display" in n["types"]}
    if (names!={"Australian National University"} or source_row["title"]!=prior["title"] or prior["epmc"]!="MED:8420547"
            or by["fullName"]!="Srinivasan MV" or prior_by["fullName"]!=author["display_name"] or prior_by["authorId"]["value"].rsplit("/",1)[-1]!=ORCID
            or author["person_id"]!=PERSON or person["orcid"]!=ORCID or person["identity_confidence"]!="confirmed"):
        raise ValueError("Publication author identity and organisation authority must agree")
    if ORG in author["organization_ids"] or any(r.get("work_id")==WORK and r.get("org_id")==ORG for r in person["affiliation_history"]):
        raise ValueError("Publication affiliation already exists at CP14")
    selected,=[r for r in orgs if r["org_id"]==ORG]
    if selected.get("ror")!=ROR or selected.get("verification_status")!="source_supported":raise ValueError("Organization authority changed")
    screening=[]
    for r in reviewed:
        for af in r["publication_affiliations"]:
            value=af["affiliation"]
            written={norm(value),*(norm(segment) for segment in value.split(","))}
            matches=[o["org_id"] for o in orgs if any(norm(n) in written for n in [o["canonical_name"],*o["name_variants"],*o.get("raw_affiliations",[])] if n)]
            qualified=r["pmid"]=="8420547"
            if (qualified and matches!=[ORG]) or (not qualified and matches):raise ValueError("Institution matching requires reinspection")
            if qualified and value not in by["affiliations"]:raise ValueError("Raw publication affiliation changed")
            screening.append(dict(work_id=r["work_id"],pmid=r["pmid"],work_key=r["work_key"],raw_affiliation=value,
                source_byline=af.get("source_byline") or af["deposited_byline"],query_id=r["query_ids"][0],
                exact_existing_name_matches=matches,decision="existing_person_and_organization_verified" if qualified else "unresolved",
                reason="同一发表版本的单人署名、PMID、OpenAlex ID、ORCID 及独立 ROR 登记均对应。" if qualified else GAPS[r["pmid"]]))
    link=dict(work_id=WORK,work_key=work["work_key"],version_id=v["version_id"],pmid="8420547",openalex="W201683192",
        person_id=PERSON,orcid=ORCID,byline_position=1,printed_byline=by["fullName"],source_affiliation=by["affiliations"][0],org_id=ORG,
        institution="Australian National University",ror=ROR,role="byline_affiliation_at_publication",
        source_queries=[PRIMARY,AUTHOR_RECEIPT,ROR_RECEIPT])
    paths=[GAP_REVIEW,INSECT_REVIEW,*[OUT/(qid+".json") for qid in link["source_queries"]]]
    counts=dict(screened_affiliation_strings=len(screening),previously_reviewed_bylines=len(reviewed),existing_organizations_checked=len(orgs),
        new_publication_affiliations=1,still_unmapped=len(screening)-1,new_bylines=0,new_affiliation_strings=0,new_organizations=0,
        new_confirmed_projects=0,external_queries=0,manual_reviews=1)
    if counts["screened_affiliation_strings"]!=7 or counts["previously_reviewed_bylines"]!=11:raise ValueError("Affiliation source population changed")
    write(REPORT,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,precanonical_commit=BASE,reviewed_at_utc=stamp(),
        counts=counts,items=screening,publication_affiliations=[link],input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in paths}))
    print(counts,flush=True)


def register(ledger):
    from integrate_run10_references import nonapplicable, source
    d=read(REPORT);rel=REPORT.relative_to(ROOT).as_posix()
    for label,h in d["input_receipts"].items():
        path=ROOT/label
        if digest(path)!=h:raise ValueError("Affiliation input changed "+label)
        ledger.input_paths.add(path)
    ledger.input_paths.add(REPORT)
    link,=d["publication_affiliations"]
    org=next(o for o in iter_logical("organizations.jsonl") if o["org_id"]==ORG)
    oldp=next(p for p in iter_logical("authors.jsonl") if p["person_id"]==PERSON)
    oldw=next(w for w in iter_logical("works.jsonl") if w["work_id"]==WORK)
    person=deepcopy(ledger.changes["authors"].get(PERSON,(oldp,oldp))[1]);w=deepcopy(ledger.changes["works"].get(WORK,(oldw,oldw))[1])
    author,=w["authors"];q=read(OUT/(PRIMARY+".json"))
    if (org["ror"]!=link["ror"] or person["orcid"]!=link["orcid"] or author["person_id"]!=PERSON or ORG in author["organization_ids"]
            or any(a.get("org_id")==ORG and a.get("work_id")==WORK for a in person["affiliation_history"])):raise ValueError("Affiliation already registered or identity differs")
    upstream=source(q,"MED:8420547","Publication byline 1 and author affiliation",link["source_affiliation"])
    orgsrc=next(s for s in org["sources"] if s["source_id"]=="ror" and s["identifier"]==ROR)
    author["organization_ids"].append(ORG)
    person["affiliation_history"].append(dict(org_id=ORG,role=link["role"],valid_from=None,valid_to=None,work_id=WORK,
        evidence_locator=upstream["evidence_locator"]+orgsrc["evidence_locator"],
        field_states={k:nonapplicable(upstream,"仅记发表时署名，任职区间不适用。") for k in ("valid_from","valid_to")}))
    ledger.modify("authors",oldp,person);ledger.people[PERSON]=person
    rid="MR-R13-AFFILIATION-"+token(WORK,PERSON,ORG)
    tid="T-affiliations_projects-"+WORK
    if tid not in ledger.latest:
        for task in iter_logical("tasks.jsonl"):
            if task["task_id"]==tid:ledger.latest[tid]=task
    if tid not in ledger.latest:raise ValueError("Missing historical affiliation task")
    oldstate=w["dimension_status"]["affiliations_projects"]
    state="partial" if oldstate in ("pending","restricted","retryable_error") else oldstate
    event=ledger.task(tid,WORK,"affiliations_projects","已登记该篇发表时署名机构。正式项目关系继续核验。",state,link["source_queries"])
    event["supporting_record_ids"].append(rid);event["normalized_parameters"]["publication_affiliation_review"]=rel
    w["dimension_status"]["affiliations_projects"]=state;ledger.modify("works",oldw,w);ledger.works[WORK]=w
    ledger.add("manual-reviews",dict(review_id=rid,run_id=RUN,review_type="publication_byline_affiliation",entity_id=WORK,
        reviewer="Codex 发表时机构复核",recorded_at_utc=d["reviewed_at_utc"],artifact=rel,notes=link["source_affiliation"]))
    return d["counts"]


if __name__=="__main__":prepare()
