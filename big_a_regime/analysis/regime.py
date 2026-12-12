"""趋势诊断：宽度、量能、置信度与三维评分。"""

import numpy as np
import pandas as pd

from big_a_regime.analysis.indicators import adx, arrangement, structure, swings
from big_a_regime.core.config import INDICES, WEIGHTS


def width_stats(market):
    """全市场宽度：站上MA200占比、涨跌家数、5日变化"""
    px = market.pivot_table(index="date", columns="thscode", values="close_price")
    px = px.where(px > 0)                     # 停牌/退市记录价格为0或空，不参与统计
    if px.shape[0] < 21 or px.shape[1] < 50:
        return None
    ma200 = px.rolling(200, min_periods=120).mean()
    above = (px > ma200)
    pct = above.sum(axis=1) / ma200.notna().sum(axis=1).replace(0, np.nan) * 100

    today, prev = px.index[-1], px.index[-2]
    chg = px.loc[today] - px.loc[prev]
    adv, dec = int((chg > 0).sum()), int((chg < 0).sum())

    p_now = float(pct.iloc[-1]) if pd.notna(pct.iloc[-1]) else None
    p_5 = float(pct.iloc[-6]) if len(pct) > 6 and pd.notna(pct.iloc[-6]) else None
    return {
        "date": str(today.date()),
        "pct_above_ma200": round(p_now, 1) if p_now is not None else None,
        "pct_chg5": round(p_now - p_5, 1) if (p_now is not None and p_5 is not None) else None,
        "adv": adv, "dec": dec,
        "universe": int(ma200.iloc[-1].notna().sum()),
    }


def width_verdict(w):
    """宽度定性：>60% 强、<40% 弱，再看5日变化修正"""
    if not w or w.get("pct_above_ma200") is None:
        return 0, "未知"
    p, d = w["pct_above_ma200"], w.get("pct_chg5") or 0.0
    if p >= 60:
        return 1, f"强（{p:.1f}%站上MA200）"
    if p <= 40:
        return -1, f"弱（{p:.1f}%站上MA200）"
    if p >= 50 and d >= 3:
        return 1, f"转强（{p:.1f}%，5日+{d:.1f}pct）"
    if p < 50 and d <= -3:
        return -1, f"转弱（{p:.1f}%，5日{d:.1f}pct）"
    return 0, f"中性（{p:.1f}%站上MA200）"


def volume_verdict(df, look=(5, 20)):
    """量能确认：成交额短均/长均比值 × 同期价格方向

    价涨放量=有效上攻(+1)，价涨缩量=无量反弹(0)，
    价跌放量=抛压证实(-1)，价跌缩量=缩量阴跌(0，衰竭待察)
    """
    if "T" not in df.columns or df["T"].notna().sum() < look[1] + 5:
        return 0, "未知", None
    t = df["T"].astype(float)
    ratio = float(t.tail(look[0]).mean() / t.tail(look[1]).mean())
    chg = float(df["C"].iloc[-1] / df["C"].iloc[-look[0]] - 1)
    tag = "放量" if ratio >= 1.1 else ("缩量" if ratio <= 0.85 else "平量")
    if chg > 0.005 and ratio >= 1.1:
        return 1, f"{tag}{ratio:.2f}×，价涨量增", ratio
    if chg < -0.005 and ratio >= 1.1:
        return -1, f"{tag}{ratio:.2f}×，价跌量增", ratio
    if chg > 0.005:
        return 0, f"{tag}{ratio:.2f}×，价涨量不济", ratio
    if chg < -0.005:
        return 0, f"{tag}{ratio:.2f}×，缩量阴跌", ratio
    return 0, f"{tag}{ratio:.2f}×，横盘", ratio


def confidence(score, v, w):
    """置信度：量能与宽度是独立信息源，用来标注三维方向的可信程度，不参与翻转"""
    d = 0 if abs(score) < 1.0 else (1 if score > 0 else -1)
    known = [x for x in (v, w) if x is not None]
    if not known:
        return "未知"
    if d == 0:                                  # 震荡：若两个独立维度同向，说明在酝酿转势
        if len(known) == 2 and known[0] == known[1] != 0:
            return "低"
        return "中"
    against = sum(1 for x in known if x == -d)
    support = sum(1 for x in known if x == d)
    if against:
        return "低"
    return "高" if support == len(known) else "中"


def diagnose(name, df, width=None):
    c = df.C
    r = {"指数": name, "K线根数": len(df)}

    last = float(c.iloc[-1])
    r["最新收盘"] = round(last, 2)
    for p in (20, 60, 120):
        r[f"MA{p}"] = round(float(c.rolling(p).mean().iloc[-1]), 2) if len(c) >= p else None
    r["MA250"] = round(float(c.rolling(250).mean().iloc[-1]), 2) if len(c) >= 250 else \
                 (round(float(c.rolling(250, min_periods=200).mean().iloc[-1]), 2) if len(c) >= 200 else None)

    mas = [v for k, v in r.items() if k.startswith("MA") and v]
    denom = r.get("MA250") or r.get("MA120") or last
    r["均线粘合度%"] = round((max(mas) - min(mas)) / denom * 100, 2) if len(mas) > 1 else None

    a, pdi, mdi = adx(df)
    r["ADX14"], r["+DI"], r["-DI"] = round(a, 1), round(pdi, 1), round(mdi, 1)

    arr = arrangement(c, r["MA20"], r["MA60"], last)
    r["均线排列"] = arr
    # 长周期位置：只作参考，不参与三维评分（避免短期反弹被过度加权）
    r["距MA250%"] = round((last / r["MA250"] - 1) * 100, 2) if r.get("MA250") else None

    # 近N日涨跌
    for p in (10, 20, 60):
        if len(c) > p:
            r[f"近{p}日涨跌%"] = round((last / float(c.iloc[-1 - p]) - 1) * 100, 2)

    # 一年窗口（250个交易日）高低点，自动取值与日期
    win = c.tail(250)
    hi, lo = win.max(), win.min()
    hi_d, lo_d = win.idxmax(), win.idxmin()
    r["一年高点"] = round(float(hi), 2)
    r["高点日期"] = str(hi_d.date())
    r["距一年高点%"] = round((last / float(hi) - 1) * 100, 2)
    r["一年低点"] = round(float(lo), 2)
    r["低点日期"] = str(lo_d.date())
    r["高于一年低点%"] = round((last / float(lo) - 1) * 100, 2)

    ret = c.pct_change().dropna()
    r["20日年化波动%"] = round(float(ret.tail(20).std() * np.sqrt(250) * 100), 1)

    hs, ls = swings(df)
    r["近期摆动高点"] = [round(float(x[1]), 1) for x in hs]
    r["摆动高点日期"] = [str(x[0].date()) for x in hs]
    r["近期摆动低点"] = [round(float(x[1]), 1) for x in ls]
    r["摆动低点日期"] = [str(x[0].date()) for x in ls]
    st = structure(hs, ls)
    r["价格结构"] = st

    # 三维评分：结构 ±1 + 均线排列 ±1 + (ADX>25 时 DI 方向 ±1)
    score = 0.0
    score += 1.0 if st == "HH+HL" else (-1.0 if st == "LH+LL" else 0.0)
    score += 1.0 if arr == "多头" else (-1.0 if arr == "空头" else 0.0)
    if a > 25:
        score += 1.0 if pdi > mdi else -1.0
    r["三维评分"] = round(score, 2)
    r["状态"] = "上升" if score >= 1.0 else ("下降" if score <= -1.0 else "震荡")

    # 置信层：量能（本指数成交额）+ 宽度（全市场），只标注不翻转
    v, v_txt, v_ratio = volume_verdict(df)
    r["成交额5/20比"] = round(v_ratio, 2) if v_ratio is not None else None
    r["量能打分"], r["量能说明"] = v, v_txt
    w_score, w_txt = width_verdict(width)
    r["宽度打分"] = None if (not width or width.get("pct_above_ma200") is None) else w_score
    r["宽度说明"] = w_txt
    r["置信度"] = confidence(score, v, r["宽度打分"])
    return r


def build_results(datamap, width=None):
    """由 {thscode: DataFrame} 生成诊断结果列表（供 CLI 与 main 共用）"""
    out = []
    for tc, name in INDICES:
        df = datamap.get(tc)
        if df is None or len(df) < 30:
            continue
        out.append(diagnose(name, df, width))
    return out


def weighted_summary(results):
    """加权分与状态；不足权重覆盖时返回 (None, None)"""
    num = sum(r["三维评分"] * WEIGHTS[r["指数"]] for r in results if r["指数"] in WEIGHTS)
    den = sum(WEIGHTS[r["指数"]] for r in results if r["指数"] in WEIGHTS)
    if not den:
        return None, None
    g = num / den
    return g, ("上升" if g > 1.0 else ("下降" if g < -1.0 else "震荡"))
