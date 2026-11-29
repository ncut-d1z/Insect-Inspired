"""Check print and online date fields for editorial-stage citations whose registry dates need comparison."""
from run10_reference_records import doi
from run13_version_screen import RUN, CP, SCREEN
from search_run11_bibliography import CR, OUT, read, request

CASES = {
    "75dbf5b4": ([113,114],"第 113 和 114 条分别写出系列 I 与 II，二者分别给出不同的副题与实验方法。现有工单落到同一个目标，系列成员及被引稿件的关系需要分别定位。"),
    "c1b6d872": ([13],"条目在待刊题名中明示系列 II 和 Spatial order。它与另一个施引书目所列系列 I 有别，当前候选的登记题名需和这两个系列成员核对。"),
    "129c8dae": ([11],"条目在待刊题名中明示系列 I 和 Elementary structure。另一个同目标工单的书目列系列 II，保留分篇与稿件身份疑义。"),
    "5f1748c4": ([70,75],"同一施引书目的两个位置均记录 Kawato 与 Wolpert 的待刊书章，并给出书名和编者。重复位置都保留，未找到当时稿件的版本号。"),
    "d5a51438": ([48],"1998 年书目明确指向 Miall 的待刊书章。印出的题名结尾为 coordination，在线登记的章节年代和稿件版次分开核对。"),
    "1eca61a5": ([67],"待刊条目直接印出期刊卷次和 DOI 10.1152/jn.00087.2004，可定位发表作品。条目未给独立的待刊稿修订号。"),
    "3950953b": ([28],"施引书目将这项狒狒视网膜研究标为 1990 年待刊，数据库使用较晚的登记日期。书目未给当时所用待刊稿的版本号。"),
    "02db6be4": ([22],"Hardie 书目第 22 条注明待刊，列出 Laughlin、Howard、Blakeslee 和丽蝇视网膜对比度编码题名。来源可定位研究作品，待刊稿修订继续待核。"),
    "fd6e3b56": ([7],"施引书目将家蝇视觉系统研究标为撰写中，只列短题和期刊。正式登记题名还有副题，缺少逐版联系。"),
    "62356008": ([37],"Heisenberg 的第 37 条列出 Han、Millar、Davis 的果蝇蘑菇体受体研究及待刊状态，未列稿件修订号。"),
    "ff84baf9": ([69,74],"同一书目的第 69 和 74 条均指向运动控制正逆模型的待刊期刊文章，两个位置均保留。"),
    "7a5eedf6": ([40],"球状体神经解剖研究条目写出天蛾种名、期刊和待刊状态，未写修订号。"),
    "778dffc0": ([147],"Schachtner 书目第 147 条明示昆虫 orcokinin 论文的作者、题名、期刊与待刊阶段，未定位当时稿件。"),
}
KEY = "P4-EDITORIAL-DATES"


def fetch():
    items=[r for r in read(SCREEN)["items"] if r["task_id"][-8:] in CASES]
    ids=sorted(set(doi(r["cited_doi"]) for r in items))
    if len(items)!=len(CASES) or not all(ids):raise ValueError("Editorial review identities changed")
    fields=("DOI","title","volume","issue","page","author","published","published-print","published-online","issued","edition-number","ISBN","container-title")
    def project(data):
        msg=data["message"]
        rows=[{k:r[k] for k in fields if k in r} for r in msg["items"]]
        for r in rows:
            r["author"]=[{k:a[k] for k in ("given","family","name") if k in a} for a in r.get("author",[])]
        got=[doi(r["DOI"]) for r in rows]
        if len(got)!=len(set(got)) or set(got)-set(ids) or len(got)!=msg["total-results"]:raise ValueError("Unbound registry dates")
        return dict(records=rows,returned_count=len(got),visible_total=msg["total-results"],missing=sorted(set(ids)-set(got)),page_complete=True)
    receipt=request(KEY,"crossref",CR,{"filter":",".join("doi:"+k for k in ids),"rows":str(len(ids))},
        [dict(task_id=r["task_id"],work_id=r["citing_work_id"]) for r in items],
        "Compare publisher-deposited print and online dates with specifically located in-press and in-preparation reference-list entries.",
        project,run_id=RUN,checkpoint=CP)
    print(receipt["query_id"],receipt["status"],receipt.get("returned_count"),flush=True)


if __name__=="__main__":fetch()
