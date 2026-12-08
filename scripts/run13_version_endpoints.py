"""Reconcile two printed citation positions while retaining their deposited text and historical edges."""
from copy import deepcopy
import json

from integrate_run10_references import source
from run10_reference_records import doi, token
from run13_version_screen import CP, RUN
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write

PRIMARY = TEMP / "reports/RUN-0013-version-reviews.json"
ADDENDUM = TEMP / "reports/RUN-0013-version-addendum.json"
GRAPH = TEMP / "reports/RUN-0013-version-endpoint-disposition.json"
REPORT = GRAPH
ready_for_canonical = True
NOWAK = "W-R12-ea2cfbe8f3f38b33c2f7"
CHAPTER = "W-R12-d7846fcdbb72c0452be1"
ARTICLE = "W-R12-f68e109cf8c5412db6fa"
NOWAK_PARENT = "W-R11-2c8ae55a95a6ceb0ca55"
PINKER = "W-R11-1ab9b189123873cbe65b"
NEDGE = "CE-R12-63bf2be2838070765499"
PEDGE = "CE-R12-1260d2da2e43c3d0cdcf"
P92 = "R-R12-fad56f5cc58316ceebbf"
N113 = "R-R12-f6c78af62a951dd32a1c"
N114 = "R-R12-3097d09ce88ce305ebb0"
KEYS = {"reference-occurrences":"occurrence_id","citation-edges":"edge_id","works":"work_id","discovery-paths":"discovery_id"}


def input_queries():
    return set()


def selected(dataset, patterns):
    manifest = read(TEMP / "partitions/manifest.json")["datasets"]
    name = dataset + ".jsonl"
    files = [TEMP/p["path"] for p in manifest[name]["parts"]] if name in manifest else [TEMP/name]
    terms = [s.encode() for s in patterns]
    for path in files:
        with path.open("rb") as stream:
            for line in stream:
                if any(t in line for t in terms):
                    yield json.loads(line)


def keydict(rows, field):
    return {r[field]:r for r in rows}


def prepare():
    if GRAPH.exists():
        raise ValueError("Endpoint disposition already prepared")
    evidence = {p for p in (PRIMARY,ADDENDUM)}
    for report, marker in ((PRIMARY, "75dbf5b4"),(ADDENDUM, "b3397d79")):
        item, = [r for r in read(report)["items"] if r["task_id"].endswith(marker)]
        evidence.update(OUT/(q+".json") for q in item["evidence_queries"])
    old = {}
    for name, ids in (("reference-occurrences",[P92,N113,N114]), ("works",[NOWAK,CHAPTER,ARTICLE]),
                      ("citation-edges",[NEDGE,PEDGE]), ("discovery-paths",[NOWAK,CHAPTER])):
        patterns = ids
        if name == "citation-edges":
            patterns = [*ids, '"cited_key":"Smolensky1990"', '"citing_key":"Pinker1988","cited_key":"Smolensky1988"']
        records = list(selected(name,patterns))
        if name == "works":
            downstream = [r["work_id"] for r in records if r["work_id"] not in ids and
                          any(s["to_entity_id"] in (NOWAK,CHAPTER) for s in r.get("discovery_path",[]))]
            if downstream:
                raise ValueError("New downstream discovery dependencies require review " + str(downstream))
            records = [r for r in records if r["work_id"] in ids]
        if name == "discovery-paths":
            records = [r for r in records if any(s["to_entity_id"] in (NOWAK,CHAPTER) for s in r["steps"])]
            if {r["work_id"] for r in records} != {NOWAK,CHAPTER} or len(records)!=2:
                raise ValueError("Re-examine inherited and alternate discovery paths")
        elif {r[KEYS[name]] for r in records} != set(ids):
            raise ValueError("Changed historical endpoint paths " + name)
        old[name] = keydict(records,KEYS[name])
    w = old["works"]
    nr = old["reference-occurrences"]
    ne, pe = (old["citation-edges"][k] for k in (NEDGE,PEDGE))
    if (pe["occurrence_ids"] != [P92] or set(ne["occurrence_ids"]) != {N113,N114}
            or nr[P92]["cited_work_id"] != CHAPTER or nr[N113]["cited_work_id"] != NOWAK or nr[N114]["cited_work_id"] != NOWAK
            or w[CHAPTER]["discovery_path"][-1]["from_entity_id"] != PINKER or doi(w[ARTICLE]["doi"]) != "10.1017/s0140525x00052432"):
        raise ValueError("Historical citation membership changed")
    independent = w[NOWAK]["discovery_path"][-1]
    loc, = independent["evidence_locator"]
    qpath = OUT/(loc["evidence_note"]+".json")
    evidence.add(qpath)
    q = read(qpath)
    if independent["from_entity_id"] == NOWAK_PARENT or independent["source_id"] != "openalex" or loc["section"] != "Matched index, 46":
        raise ValueError("Re-examine independent Nowak discovery")
    parent, = [r for r in q["records"] if r["source_identifier"] == loc["identifier"] and r["work_id"] == independent["from_entity_id"]]
    if not parent["reference_ids"][45] == w[NOWAK]["identifiers"]["openalex"]:
        raise ValueError("Independent indexed target changed")
    counts = dict(printed_targets_identified=3, erroneous_indexed_positions=2, newly_supported_exact_manuscript_revisions=0,
                  canonical_position_journal_rebindings=1, conflicting_unassigned_positions=1,
                  old_single_position_edges_marked_conflicting=1, old_multi_position_edges_retaining_support=1,
                  newly_supported_citation_edges=1, discovery_paths_pending_independent_support=1,
                  stored_downstream_works_relying_on_conflicting_hop=0)
    notes = dict(nowak="第113条另指系列 I，缺该 Work 的规范登记。第114条和另一施引者的 OpenAlex 书目第46项分别支持系列 II 的引文和准入。"
                 "系列 II 第一作者 Nowak，合作者 Bullier。系列 I 与 II 两篇的页码和期刊标识均已核对。",
                 smolensky="Pinker 第92条给出期刊文章。书章无其他支持该引文的条目或合法发现路径。将书章原边及主发现路径记为有冲突，保留 Work、键与原始登记。"
                 "期刊作者 Paul Smolensky，书目位置重新绑定到期刊 Work。待刊稿修订与期刊作品身份分别登记。书章恢复递归准入需要有据的独立发现路径。")
    write(GRAPH,dict(run_id=RUN,checkpoint_id=CP,scope_id=SCOPE,recorded_at_utc=stamp(), counts=counts, decisions=notes,
          historical_records=old,input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in sorted(evidence)}))
    print(counts,flush=True)


def register(canonical):
    graph = read(GRAPH)
    for name, fingerprint in graph["input_receipts"].items():
        p = ROOT/name
        if digest(p) != fingerprint:
            raise ValueError("Endpoint evidence changed " + name)
        canonical.input_paths.add(p)
    canonical.input_paths.add(GRAPH)
    old = graph["historical_records"]
    pm = read(OUT/"Q-RUN13-P4-EDITORIAL-PUBMED-A1.json")
    cr = read(OUT/"Q-RUN13-P4-ADD-SMOLENSKY-A1.json")
    psrc = source(cr,"10.1017/s0140525x00052432","Pinker bibliography position 92 and registered journal metadata",graph["decisions"]["smolensky"])
    nsrc = source(pm,"MED:9504843","Printed series I at bibliography position 113",graph["decisions"]["nowak"])
    n2src = source(pm,"MED:9504844","Printed series II at bibliography position 114",graph["decisions"]["nowak"])

    def mark(dataset, key, change):
        previous = old[dataset][key]
        if key in canonical.changes[dataset] or key in canonical.adds[dataset]:
            raise ValueError("Duplicate endpoint mutation " + key)
        revised = deepcopy(previous)
        change(revised)
        canonical.modify(dataset,previous,revised)

    def pinker_position(row):
        row.update(cited_work_id=ARTICLE, identity_confidence="confirmed", verification_status="source_supported",
                   candidate_ids=sorted(set(row["candidate_ids"]) | {"10.1017/s0140525x00052432"}))
        row["source"]["evidence_locator"].extend(psrc["evidence_locator"])

    def nowak_position(row):
        row.update(cited_work_id=None, identity_confidence="ambiguous", verification_status="conflicting",
                   failure_reason="printed_series_I_vs_indexed_series_II", candidate_ids=sorted(set(row["candidate_ids"]) | {"10.1007/s002210050304","MED:9504843","MED:9504844"}))
        row["source"]["evidence_locator"].extend(nsrc["evidence_locator"])

    def pinker_edge(row):
        row.update(occurrence_ids=[],verification_status="conflicting")
        row["discovery_sources"].append(psrc)

    def nowak_edge(row):
        row["occurrence_ids"] = [N114]
        old_source = deepcopy(row["discovery_sources"][0])
        old_source["verification_status"] = "conflicting"
        row["discovery_sources"] = [deepcopy(old["reference-occurrences"][N114]["source"]),n2src,old_source]

    def chapter_work(row):
        row["discovery_path"][-1]["verification_status"] = "conflicting"
        row["review_condition"] = ((row.get("review_condition") or "") + " Pinker 第92条对应期刊文章。此书章的历史发现关系有冲突，待独立发现路径后恢复递归准入。").strip()

    def chapter_path(row):
        row["steps"][-1]["verification_status"] = "conflicting"
        row["source_supported_relation"] = False

    mark("reference-occurrences",P92,pinker_position)
    mark("reference-occurrences",N113,nowak_position)
    mark("citation-edges",PEDGE,pinker_edge)
    mark("citation-edges",NEDGE,nowak_edge)
    mark("works",CHAPTER,chapter_work)
    path, = [r for r in old["discovery-paths"].values() if r["work_id"]==CHAPTER]
    mark("discovery-paths",path["discovery_id"],chapter_path)
    pair = ("Pinker1988","Smolensky1988")
    canonical.add("citation-edges",dict(edge_id="CE-R13-"+token(*pair),citing_key=pair[0],cited_key=pair[1],
                  occurrence_ids=[P92],discovery_sources=[old["reference-occurrences"][P92]["source"],psrc],verification_status="source_supported",
                  citation_roles=["unknown"],context_locators=[],date=canonical.now[:10]))
    return graph["counts"]


if __name__ == "__main__":
    prepare()
