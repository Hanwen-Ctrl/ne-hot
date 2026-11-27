# -*- coding: utf-8 -*-
"""聚簇准确率自检：用内建人工金标对验证"同事件合并 / 异事件不合并"。

用法：python tools/eval_cluster.py [--verbose]
金标样本内置在脚本里，不依赖 data/raw.json 的滚动窗口，任何时间、任何机器都可复现。
改动 match_reason / cluster_items 后重跑本脚本，precision 必须保持 100%，
recall 不低于 80%，否则不要提交。
"""
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import nehot  # noqa: E402

REF = datetime(2026, 11, 27, 4, 0, tzinfo=timezone.utc)

# (是否应合并, 标题A, 来源A, 标题B, 来源B, 说明)
GOLDEN = [
    # ---- 应合并：不同媒体报道同一件事（英文） ----
    (True, "US Senate passes bipartisan permitting reform bill BAAJA",
           "PV Tech", "Senate passes BAAJA permitting reform bill", "Utility Dive",
     "美参院通过许可改革法案"),
    (True, "Google and Voltus expand PJM virtual power plant to 1GW",
           "Canary Media", "Google plans big virtual power plant in energy-strapped PJM",
           "Utility Dive", "Google PJM 虚拟电厂扩至 1GW"),
    (True, "Sumitomo invests US$200 million in Hero Future Energies",
           "PV Tech", "Sumitomo Corporation invests in Hero Future Energies", "Energy-Storage.News",
     "住友投资印度 Hero Future"),
    (True, "Renalfa IPP, Eurowind inaugurate 242MW solar-plus-storage hybrid",
           "PV Tech", "Eurowind and Renalfa IPP inaugurate 242MW solar-storage plant",
           "Energy-Storage.News", "保加利亚 242MW 光储并网"),
    (True, "AGL’s 500MWh Abermain battery storage system cleared",
           "Energy-Storage.News", "AGL refers 500MWh Abermain BESS in Queensland", "PV Tech",
     "同一项目 cleared / refers 两个阶段"),
    (True, "Tesla deploys 29 mobile Supercharger stalls for Thanksgiving travel",
           "Electrek", "Tesla adds 29 mobile Supercharger stalls ahead of Thanksgiving",
           "InsideEVs", "特斯拉感恩节移动超充扩容"),
    # ---- 应合并：中文同题，不同媒体表述 ----
    (True, "国家能源局：1—10月全国电力市场交易电量同比增长18.3%",
           "国家能源局·要闻", "1—10月全国电力市场交易电量同比增长18.3%", "索比光伏网",
     "同一组电力市场交易数据被转载"),
    (True, "宁夏出台规划：有序推进绿色氢氨醇产业发展",
           "索比氢能网", "宁夏发布氢能规划，有序推进绿色氢氨醇产业发展", "中国储能网",
     "宁夏氢氨醇规划"),
    (True, "16.3亿元！新疆5万吨氢储能调峰电站项目中标结果公示",
           "索比氢能网", "16.3亿元！新疆5万吨氢储能调峰电站项目中标", "电池网",
     "新疆氢储能调峰电站中标"),
    # ---- 不应合并：主体相同但事件不同 ----
    (False, "Scatec’s US$650 million solar-plus-storage project for Egypt Aluminium",
            "PV Tech", "Scatec, investment banks close US$217 million investment",
            "Energy-Storage.News", "同一公司两个不同项目融资"),
    (False, "Calibrant Energy secures US$145 million", "Energy-Storage.News",
            "Deriva secures US$540 million", "PV Tech", "两家公司各自融资"),
    (False, "Vikram Solar to begin TOPCon cell production", "PV Tech",
            "Vikram Solar subsidiary to build 7.5GWh BESS", "Energy-Storage.News",
            "同公司两条不同业务消息"),
    (False, "Rooftop solar installations in Australia hit strongest six-month", "PV Tech",
            "Australia home battery installations surge 52%", "Energy-Storage.News",
            "屋顶光伏装机 vs 户用储能装机"),
    (False, "AGL refers 2GWh BESS in Queensland", "Energy-Storage.News",
            "Samsung C&T refers 800MWh Darnum BESS", "Energy-Storage.News",
            "同走 EPBC 流程的不同储能项目"),
    (False, "Pacific Blue refers 855MWh battery storage", "PV Tech",
            "Edify Energy refers 800MW Glenarbon", "PV Tech", "不同开发商不同规模"),
    # ---- 不应合并：中文同领域不同事件 ----
    (False, "16.3亿元！新疆5万吨氢储能调峰电站项目中标结果公示", "索比氢能网",
            "200MW/400MWh！赣州经开区燕丰独立储能电站项目EPC终止招标", "中国储能网",
     "两个不同储能项目"),
    (False, "算账：工商业光伏配储划算吗？", "索比光伏网",
            "3.6亿欧元资助！西班牙力推农业光伏配储项目", "索比光伏网",
     "国内选题 vs 海外项目"),
    (False, "华宝新能消费级VPP落地纽约，家庭光储开始为电网削峰", "索比光伏网",
            "华宝新能孙中伟：千亿户用光储从来不是赚快钱的生意", "中国储能网",
     "同公司落地动作 vs 高管访谈"),
    (False, "欣旺达与Acelerex签署5GWh储能合作备忘录", "电池网",
            "4GWh！一全固态电池项目落地江苏苏州", "中国储能网", "不同企业不同项目"),
]


def make_item(idx, title, source, ref=REF):
    sid = "src-" + str(source)
    return {
        "title": title,
        "url": f"https://example.com/{idx}",
        "source": source,
        "source_id": sid,
        "summary": "",
        "published": ref - timedelta(hours=3),
        "tier": "T2",
        "region": "cn" if any("\u4e00" <= ch <= "\u9fff" for ch in title) else "global",
        "lang": "zh" if any("\u4e00" <= ch <= "\u9fff" for ch in title) else "en",
    }


def main():
    verbose = "--verbose" in sys.argv
    # 一次性构造全部样本，让 idf / rare 词统计贴近真实批量运行的情形
    items, index = [], []
    for n, row in enumerate(GOLDEN):
        a = make_item(f"{n}a", row[1], row[2])
        b = make_item(f"{n}b", row[3], row[4])
        items.extend([a, b])
        index.append((a, b))
    idf = nehot.prepare_items(items)

    tp = fp = fn = tn = 0
    for (expect, _ta, _sa, _tb, _sb, note), (a, b) in zip(GOLDEN, index):
        reason = nehot.match_reason(a, b, idf)
        got = reason is not None
        if expect and got:
            tp += 1
        elif expect and not got:
            fn += 1
        elif not expect and got:
            fp += 1
        else:
            tn += 1
        if verbose or got != expect:
            print(f"[{'OK ' if got == expect else 'FAIL'}] {note}: "
                  f"期望{'合并' if expect else '不合并'}，"
                  f"实际{'合并(' + reason + ')' if got else '不合并'}")
            if verbose or got != expect:
                print(f"        A: {a['title'][:80]}")
                print(f"        B: {b['title'][:80]}")

    # 端到端：把全部样本丢进真实聚簇流程，检查正例是否真的落进同一簇
    clusters = nehot.cluster_items([dict(it) for it in items])
    pos = [i for i, row in enumerate(GOLDEN) if row[0]]
    merged = 0
    for i in pos:
        a, b = index[i]
        ca = [c for c in clusters if any(x["url"] == a["url"] for x in c["items"])]
        cb = [c for c in clusters if any(x["url"] == b["url"] for x in c["items"])]
        if ca and cb and ca[0] is cb[0]:
            merged += 1
        elif verbose:
            print(f"    聚簇未合并：{GOLDEN[i][5]}")
    multi = len([c for c in clusters if len(c["items"]) > 1])

    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    cluster_recall = merged / len(pos) if pos else 1.0
    print(f"\n金标对 {len(GOLDEN)} 组：TP={tp} FP={fp} FN={fn} TN={tn}")
    print(f"配对判定 precision={precision:.2%}  recall={recall:.2%}")
    print(f"端到端聚簇：{len(items)} 条 → {len(clusters)} 簇，多成员簇 {multi} 个，"
          f"正例入簇率 {cluster_recall:.2%}")
    ok = precision >= 1.0 and recall >= 0.8 and cluster_recall >= 0.8
    print("\n✅ 通过（precision=100%、recall>=80%、端到端入簇率>=80%）" if ok
          else "\n❌ 未达标（要求 precision=100%、recall>=80%、端到端入簇率>=80%）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
