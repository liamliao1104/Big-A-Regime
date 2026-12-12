"""Markdown 诊断报告渲染。"""

from big_a_regime.analysis.regime import width_verdict
from big_a_regime.core.config import WEIGHTS

FIELD_ORDER = ["最新收盘", "MA20", "MA60", "MA120", "MA250", "距MA250%",
               "均线粘合度%", "均线排列", "ADX14", "+DI", "-DI", "价格结构",
               "近10日涨跌%", "近20日涨跌%", "近60日涨跌%",
               "一年高点", "高点日期", "距一年高点%",
               "一年低点", "低点日期", "高于一年低点%",
               "20日年化波动%", "成交额5/20比",
               "三维评分", "量能打分", "量能说明", "宽度打分", "宽度说明",
               "状态", "置信度",
               "近期摆动高点", "近期摆动低点", "K线根数"]

SUMMARY_COLS = ["指数", "状态", "量能", "宽度", "置信度", "均线排列",
                "价格结构", "ADX14", "三维评分", "最新收盘", "距一年高点%"]

# 汇总表头 → 明细字段名（表头简短，取值用明细字段）
SUMMARY_ALIAS = {"量能": "量能打分", "宽度": "宽度打分"}

SIGN_FMT = {1: "+1", 0: "0", -1: "−1", None: "—"}


def print_report(r):
    print(f"\n===== {r['指数']} =====")
    for k in FIELD_ORDER:
        if k in r:
            print(f"{k}: {r[k]}")


def render_markdown(results, meta):
    """结构化 Markdown：一张汇总表 + 每个指数的明细表，人读顺、机器也好解析"""
    L = [f"# A股趋势诊断 · {meta['date']}", "",
         f"> 数据源：同花顺金融数据API（fuyao） ｜ 样本窗口 {meta['start']} ~ {meta['end']} ｜ "
         f"生成时间 {meta['generated']}", "", "## 一、综合结论", "",
         "| " + " | ".join(SUMMARY_COLS) + " |", "|" + "---|" * len(SUMMARY_COLS)]

    for r in results:
        cells = []
        for c in SUMMARY_COLS:
            v = r.get(SUMMARY_ALIAS.get(c, c), "")
            if c == "三维评分":
                cells.append(f"{v:+.2f}")
            elif c in ("量能", "宽度"):
                cells.append(SIGN_FMT.get(v, "—"))
            elif c == "距一年高点%":
                cells.append(f"{v:+.2f}%")
            elif isinstance(v, float):
                cells.append(f"{v:.2f}")
            else:
                cells.append(str(v))
        L.append("| " + " | ".join(cells) + " |")
    L.append("")

    if meta.get("weighted") is not None:
        w_txt = " / ".join(f"{k} {v:g}" for k, v in WEIGHTS.items())
        L.append(f"**加权分 {meta['weighted']:+.2f} → {meta['weighted_state']}**"
                 f"（{w_txt}）")
        L.append("")
        above = [r["指数"] for r in results if r["三维评分"] > 0]
        below = [r["指数"] for r in results if r["三维评分"] < 0]
        if below and not above:
            L.append(f"{len(results)}只指数无一为正，方向一致向下。")
        elif above and not below:
            L.append(f"{len(results)}只指数全部为正，方向一致向上。")
        else:
            L.append(f"内部背离：{('、'.join(above)) or '无'} 偏强，"
                     f"{('、'.join(below)) or '无'} 偏弱，属结构性分化而非单边行情。")
        L.append("")

    # 市场宽度：独立信息源，用来标注上表方向的可信程度
    w = meta.get("width")
    L += ["## 二、市场宽度（全市场口径）", ""]
    if w and w.get("pct_above_ma200") is not None:
        d5 = f"，5日 {w['pct_chg5']:+.1f}pct" if w.get("pct_chg5") is not None else ""
        _, w_txt = width_verdict(w)
        L += [f"- 数据日期：{w.get('date', '—')}",
              f"- 站上 MA200 占比：**{w['pct_above_ma200']}%**"
              f"（有效样本 {w['universe']} 只{d5}）",
              f"- 涨跌家数：{w['adv']} 涨 / {w['dec']} 跌"
              f"（{w['adv'] / max(w['adv'] + w['dec'], 1) * 100:.1f}% 上涨）",
              f"- 判定：{w_txt}", "",
              "> 宽度是领先指标，价格是确认指标。两者背离时以宽度为早期预警、以价格为操作依据。", ""]
    else:
        reason = meta.get("width_note") or "未启用（--no-width）"
        L += [f"**宽度数据不可用**：{reason}", "",
              "宽度维度记为缺失，置信度相应降级，不影响方向判定。", ""]

    confs = [r.get("置信度") for r in results]
    if confs:
        cnt = {k: sum(1 for x in confs if x == k) for k in ("高", "中", "低", "未知")}
        L += [f"**置信度**：高 {cnt['高']} / 中 {cnt['中']} / 低 {cnt['低']}"
              + (f" / 未知 {cnt['未知']}" if cnt["未知"] else "")
              + "。高＝量能与宽度同向支持，低＝至少一维背离，缺数据按中处理。", ""]

    L.append("## 三、逐指数明细")
    for r in results:
        L += ["", f"### {r['指数']}", "", "| 指标 | 数值 |", "|---|---|"]
        for k in FIELD_ORDER:
            if k not in r:
                continue
            v = r[k]
            if k == "近期摆动高点":
                ds = r.get("摆动高点日期", [])
                v = " / ".join(f"{a}@{b}" for a, b in zip(v, ds)) if ds else v
            elif k == "近期摆动低点":
                ds = r.get("摆动低点日期", [])
                v = " / ".join(f"{a}@{b}" for a, b in zip(v, ds)) if ds else v
            elif k in ("量能打分", "宽度打分"):
                v = SIGN_FMT.get(v, "—")
            elif isinstance(v, list):
                v = ", ".join(str(x) for x in v)
            L.append(f"| {k} | {v} |")

    L += ["", "---", "",
          "判读规则：三维评分 = 价格结构(±1) + 均线排列(±1) + ADX>25 时 DI 方向(±1)；"
          "≥+1 上升、≤−1 下降、其余震荡。三维只测价格自身，负责方向。", "",
          "量能 = 成交额5日均/20日均 × 同期价格方向：价涨放量 +1、价跌放量 −1，"
          "量价不匹配记 0。宽度 = 全市场站上 MA200 占比（≥60% +1、≤40% −1）"
          "叠加 5 日变化（±3pct 触发转强/转弱）。两者不参与翻转，只决定置信度："
          "同向支持为高，任一维背离为低。距MA250% 仅作长周期参考，不参与评分。", "",
          "> 本分析为研究参考，不构成投资建议。", ""]
    return "\n".join(L)
