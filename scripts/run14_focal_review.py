"""Bind eight original Chinese summaries and publication bylines to checked abstract fingerprints."""
from collections import defaultdict
from hashlib import sha256
from run10_reference_records import doi, identifiers, norm
from run11_source_limits import private_directory
from run13_gap_review import checked_name
from run13_insect_addendum import register as register_reviews
from run14_recursive import CP, RUN
from search_run11_bibliography import OUT, ROOT, SCOPE, TEMP, digest, read, stamp, write
from storage import iter_logical, matching_logical

REPORT = TEMP / "reports" / (RUN + "-focal-reviews.json")
PRIMARY = "Q-RUN14-FOCAL-INSECT-A1"
REGISTRY = "Q-RUN14-FOCAL-BYLINE-GRANTS-A1"
# Topic candidates identify the question addressed by the published abstract.
NOTES = {
    "Baird2005": ("d41e154302de4cbf88a3fa24ca68b84f8a383052d292b06acbc6f0e3e4403514", ["L02","L08"],
        "在可改变墙面图案运动、对比度和纹理的隧道中，蜜蜂随视网膜图像运动调节飞速。飞速对所试对比度和纹理变化较稳健；去除图像运动线索后，调速能力明显下降。",
        "证据来自自由飞行的行为调节。对比度和纹理的鲁棒性适用于所试条件，局部神经速度编码偏差及公制速度估计仍待核实。"),
    "Dittmar2010": ("7adcbc18d73fe41919da86eb568c5c2f94a60b405cacacfe01865a41d4fe0553", ["L01","L08"],
        "蜜蜂能利用与背景对比度和纹理相同的地标定位目标。作者比较飞行记录与仿真，提出蜜蜂的近地标运动产生相对运动线索，光流幅度快照匹配可解释搜索行为。",
        "摘要支持目标附近的相对运动线索。快照匹配是作者提出的解释，深度真值误差和独立的神经实现仍待核实。"),
    "Hateren1999": ("0e026383b6e621ad6ee0332ca9bc3502aa78f160ec089cc126d9ee8d56e26f63", ["L04","L06"],
        "传感线圈记录显示，丽蝇头部以相对反向滚转补偿胸部滚转。头部快速偏航晚于胸部启动、早于胸部结束。两次快速转动之间头部较稳定，角速度多在每秒 0 至 100 度。作者据此讨论旋转和平移光流的时序分离。",
        "摘要直接报告头胸运动。对含噪光流处理的益处是作者的解释，一般混合运动的六自由度估计仍待核实。"),
    "Schilstra1999": ("10f743cff0273e8c7f4884f8f05e2ce825ce0819d6951d20c97d6b3d037367ce", ["L04","L06"],
        "作者用胸部线圈测量丽蝇在边长 40 厘米的笼内巡航。快速转向约持续 20 至 30 毫秒，胸部依次滚转、俯仰并偏航，再回到近水平姿态。摘要报告最高飞速约每秒 1.2 米。",
        "该文提供自由飞行运动学条件。胸部测量可用于与配套头动研究比较，视觉解码器的性能仍待核实。"),
    "Tammero2002": ("0365be37a6f2b47501f6cfdb2a2553a11b6dcab798d7af025dbf836e6ed6ce2e", ["L03","L08"],
        "系留果蝇看到侧方方块扩张时产生左右翼搏振幅差，正面扩张则诱发翼频增加和伸腿。扩张速率改变了反应时延，作者据此提出分开的通路参与避碰和着陆。",
        "行为反应的空间和时间差异支持通路假设。具体神经通路及自由飞行条件下的推广仍待核实。"),
    "Schnell2010": ("1a2120f54ba525a63e66fd949d7ca147812d17051bdb8296ce62e4db2fe151e3", ["L02","L06"],
        "果蝇三类水平系统细胞的全细胞记录显示，同侧视野由前向后运动引起兴奋，反向运动引起抑制。对比度及速度依赖与相关型运动检测模型相符。染料注入提示同侧细胞和对侧切向细胞之间存在耦联。",
        "结果涉及果蝇水平系统细胞。其与丽蝇的连接和树突存在差异，具体 VS 细胞的感受野机制仍待独立核实。"),
    "Theobald2010": ("769837e6b971d541ce7f5a701767f3a545d5cfa7f379bbc29a0d1a76ce37b68e", ["L03","L06"],
        "作者向系留果蝇施加沿三个主轴变化的光流，估计光流到左右翼搏振幅的线性滤波器。摘要报告纯延迟约 20 毫秒、峰值时间约 100 毫秒。六类刺激中有五类的预测解释了过半方差；偏航条件下逐只测量改善了预测。",
        "报告的延迟和解释方差适用于该系留行为与刺激集合。自然飞行以及不同细胞群的瞬态泛化仍待核实。"),
    "Portelli2011": ("ae6c63dbedbe3dd3ed13d11d039a14b70953e0d437c84d56877340baf59d4c8b", ["L01","L08"],
        "蜜蜂飞过先垂直收窄、再水平收窄的隧道时，速度随最小截面变化。摘要报告背侧光流也参与调速，水平或垂直相对两侧光流和中较大的一项近似保持恒定。作者指出 ALIS 反馈模型与这些行为结果相符。",
        "结果支持该隧道条件下的背侧光流调速。绝对距离恢复、其他场景的尺度误差和神经实现仍待核实。"),
}


def prepare():
    q, registry = (read(OUT / (n+".json")) for n in (PRIMARY,REGISTRY))
    if q["status"] != "success" or registry["status"] != "success":
        raise ValueError("Missing publication inputs")
    texts = read(private_directory(RUN)/"focal-published-abstracts.json")
    pub = {doi(r["DOI"]):r for r in registry["records"]}
    targets = {r["work_id"]:r for r in q["records"]}
    works = {w["work_id"]:w for w in matching_logical("works.jsonl",{"work_id":targets})}
    versions = defaultdict(list)
    for v in iter_logical("versions.jsonl"):
        if v["work_id"] in works and doi(works[v["work_id"]]["doi"]) in identifiers(v):
            versions[v["work_id"]].append(v["version_id"])
    items = []
    for wid, r in targets.items():
        w = works[wid]
        key = w["work_key"]
        d = doi(r["doi"])
        expected, topics, summary, boundary = NOTES[key]
        if (not w["discovery_path"] or w["abstract_items"] or len(versions[wid])!=1 or doi(w["doi"])!=d
                or norm(r["title"])!=norm(w["canonical_title"]) or sha256(texts[d].encode()).hexdigest()!=expected
                or r["abstract_sha256"]!=expected or not any(norm(t)==norm(r["title"]) for t in pub[d]["title"])):
            raise ValueError("Changed article or abstract " + key)
        a = r["authors"]
        b = pub[d].get("author") or []
        matches = len(w["authors"])==len(a)==len(b) and all(checked_name(x,y["lastName"]) and checked_name(x,z["family"])
                                                            for x,y,z in zip(w["authors"],a,b))
        items.append(dict(work_id=wid,work_key=key,doi=d,pmid=r["id"],title=r["title"],version_id=versions[wid][0],
                          query_ids=[PRIMARY,REGISTRY],byline=[x["fullName"] for x in a],byline_order_matches=matches,
                          publication_affiliations=[dict(source_byline=x["fullName"],affiliation=v) for x in a for v in x.get("affiliations",[])],
                          indexed_grants=r["grant_registrations"],deposited_funders=pub[d].get("funder") or [],
                          review=dict(abstract_sha256=expected,topic_candidates=topics,summary_zh=summary,boundary=boundary),
                          remaining=boundary))
    if {r["work_key"] for r in items}!=set(NOTES):
        raise ValueError("Incomplete focused cohort")
    counts=dict(reviewed_abstracts=len(items),checked_bylines=len(items),matched_author_order=sum(r["byline_order_matches"] for r in items),
                checked_byline_positions=sum(len(r["byline"]) for r in items),
                deposited_affiliation_strings=sum(len(r["publication_affiliations"]) for r in items),
                indexed_funding_entries=sum(len(r["indexed_grants"]) for r in items),
                identified_grant_strings=sum(bool(g.get("grantId")) for r in items for g in r["indexed_grants"]),
                new_confirmed_projects=0,new_eligible_assessments=0,manual_reviews=len(items))
    paths=[OUT/(n+".json") for n in (PRIMARY,REGISTRY)]
    write(REPORT,dict(run_id=RUN,scope_id=SCOPE,checkpoint_id=CP,reviewed_at_utc=stamp(),items=items,counts=counts,
                      input_receipts={p.relative_to(ROOT).as_posix():digest(p) for p in paths}))
    print(counts,flush=True)


def register(ledger):
    return register_reviews(ledger,report_path=REPORT,primary=PRIMARY,run_id=RUN,id_prefix="R14")


if __name__=="__main__":
    prepare()
