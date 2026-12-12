"""双面板趋势诊断图：沪深300 近一年 + 其余指数近60日归一。"""

import argparse
import os
import sys
from datetime import datetime, timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from big_a_regime.analysis.regime import diagnose
from big_a_regime.core.config import CST, INDICES, REPORT_DIR
from big_a_regime.data.fuyao import fetch_indices

# ============================================================
# 中文字体探测
# ============================================================
CJK_CANDIDATES = ["PingFang SC", "Heiti SC", "Hiragino Sans GB", "Songti SC",
                  "Microsoft YaHei", "SimHei", "Noto Sans CJK SC",
                  "Source Han Sans SC", "WenQuanYi Zen Hei", "Arial Unicode MS"]


def detect_cjk_font():
    from matplotlib import font_manager
    for name in CJK_CANDIDATES:
        try:
            font_manager.findfont(name, fallback_to_default=False)
            return name
        except Exception:
            continue
    return None


CJK = detect_cjk_font()
if CJK:
    plt.rcParams["font.sans-serif"] = [CJK] + plt.rcParams["font.sans-serif"]
    plt.rcParams["axes.unicode_minus"] = False


def T(cn, en):
    """有中文字体用中文，没有则英文"""
    return cn if CJK else en


# ============================================================
# 绘图
# ============================================================

EN_STATE = {"上升": "uptrend", "下降": "downtrend", "震荡": "range"}

# 各指数固定配色，Panel 2 循环取用
COLORS = {"沪深300": "#1f3b57", "中证500": "#3b6ea8",
          "创业板指": "#a3517f", "科创50": "#2e8b74"}
EN_NAME = {"沪深300": "CSI 300", "中证500": "CSI 500",
           "创业板指": "ChiNext", "科创50": "STAR 50"}


def attach_state_en(r):
    """补一个英文状态词，供无中文字体环境使用"""
    r["state_en"] = EN_STATE.get(r["状态"], r["状态"])
    return r


def parse_events(raw):
    """['2026-11-27:政策底'] -> [(Timestamp, '政策底')]"""
    out = []
    for e in raw or []:
        d, _, label = e.partition(":")
        out.append((pd.Timestamp(d), label.strip() or d))
    return out


def draw(datamap, by_name, events, out_path):
    """datamap: {thscode: DataFrame}；by_name: {指数名: 诊断结果}"""
    hs = datamap["000300.SH"]
    rh = by_name["沪深300"]

    fig, axes = plt.subplots(2, 1, figsize=(13.5, 10.2),
                             gridspec_kw={"height_ratios": [1.3, 1]})
    plt.rcParams["font.size"] = 11

    # ---------------- Panel 1: 沪深300 近一年 ----------------
    ax = axes[0]
    h1 = hs.tail(250)
    ax.plot(h1.index, h1.C, color="#1f3b57", lw=1.5,
            label=T("沪深300 收盘", "CSI 300 close"))
    for p, col in [(20, "#e08b3c"), (60, "#3f8f5f"), (250, "#b03a48")]:
        ma = h1.C.rolling(p, min_periods=max(15, p // 2)).mean()
        ax.plot(h1.index, ma, color=col, lw=1.15, ls="--",
                label=f"MA{p}" if len(h1) >= p else f"MA{p}({T('近似','partial')})")

    # 峰值与低点：由 diagnose() 自动给出，不写死坐标
    hi, hi_d = rh["一年高点"], pd.Timestamp(rh["高点日期"])
    lo, lo_d = rh["一年低点"], pd.Timestamp(rh["低点日期"])

    # 上下留白，避免标注贴边被裁
    ymin, ymax = ax.get_ylim()
    pad = (ymax - ymin) * 0.12
    ax.set_ylim(ymin - pad, ymax + pad)
    y_lo, y_hi = ax.get_ylim()

    # 标注方向按极值在窗口中的位置自适应，避免溢出轴外或压线
    span = h1.index[-1] - h1.index[0]
    frac = lambda d: (d - h1.index[0]) / span if span else 0.5
    bbox = dict(boxstyle="round,pad=0.28", fc="white", ec="none", alpha=0.86)
    pk_off = (10, -26) if frac(hi_d) < 0.5 else (-150, -26)
    lo_off = (16, 20) if frac(lo_d) < 0.6 else (-155, 22)

    ax.scatter([hi_d], [hi], color="#1f3b57", s=42, zorder=5)
    ax.annotate(T(f"一年高点 {hi:.0f}（{hi_d:%Y-%m-%d}）",
                  f"peak {hi:.0f} ({hi_d:%Y-%m-%d})"),
                xy=(hi_d, hi), textcoords="offset points", xytext=pk_off,
                fontsize=9, color="#1f3b57", bbox=bbox, zorder=6,
                arrowprops=dict(arrowstyle="->", color="#1f3b57", lw=0.9))

    ax.scatter([lo_d], [lo], color="#b03a48", s=42, zorder=5)
    ax.annotate(T(f"一年低点 {lo:.0f}（{lo_d:%Y-%m-%d}）\n自低点 {rh['高于一年低点%']:+.1f}%",
                  f"low {lo:.0f} ({lo_d:%Y-%m-%d})\n{rh['高于一年低点%']:+.1f}% off the low"),
                xy=(lo_d, lo), textcoords="offset points", xytext=lo_off,
                fontsize=9, color="#b03a48", bbox=bbox, zorder=6,
                arrowprops=dict(arrowstyle="->", color="#b03a48", lw=0.9))

    # 当前收盘水平线
    last = rh["最新收盘"]
    ax.axhline(last, color="#999", lw=0.7, ls=":")
    ax.text(h1.index[2], last,
            T(f"  收盘 {last:.0f}（距高点 {rh['距一年高点%']:+.1f}%）",
              f"  close {last:.0f} ({rh['距一年高点%']:+.1f}% from peak)"),
            fontsize=8.6, color="#666", va="bottom")

    for ev in events:
        d, label = ev
        ax.axvline(d, color="#c9a227", lw=1.5, alpha=0.8)
        ax.text(d, y_hi - (y_hi - y_lo) * 0.02, " " + label, fontsize=8.6,
                color="#8a6d00", va="top", ha="left")

    conf = rh.get("置信度", "")
    conf_en = {"高": "high", "中": "mid", "低": "low", "未知": "n/a"}.get(conf, "")
    ax.set_title(
        T(f"Panel 1  沪深300 近一年：{rh['状态']}（三维评分 {rh['三维评分']:+.1f}，置信度 {conf or '—'}），"
          f"结构 {rh['价格结构']}，均线 {rh['均线排列']}",
          f"Panel 1  CSI 300, trailing 12M: {rh['state_en']} (score {rh['三维评分']:+.1f}, "
          f"confidence {conf_en}), "
          f"{rh['价格结构']}, {'bull' if rh['均线排列']=='多头' else ('bear' if rh['均线排列']=='空头' else 'mixed')} MA stack"),
        fontsize=11.5, loc="left")
    ax.set_ylabel(T("指数点位", "Index level"))
    ax.legend(loc="lower left", fontsize=9, ncol=4, frameon=False)
    ax.grid(alpha=0.22, ls=":")

    # ---------------- Panel 2: 其余指数近60日（归一） ----------------
    ax2 = axes[1]
    peers = [(name, datamap[tc], by_name[name]) for tc, name in INDICES
             if name != "沪深300" and tc in datamap and name in by_name]
    n = min([60] + [len(df) for _, df, _ in peers])
    states = []
    for name, df, r in peers:
        d60 = df.tail(n)
        b = float(d60.C.iloc[0])
        col = COLORS.get(name, "#666")
        ax2.plot(d60.index, d60.C / b * 100, color=col, lw=1.7,
                 label=T(f"{name}（{d60.index[0]:%m-%d}=100）",
                         f"{EN_NAME.get(name, name)} ({d60.index[0]:%m-%d}=100)"))
        ax2.plot(d60.index, d60.C.rolling(20, min_periods=5).mean() / b * 100,
                 color=col, lw=1.0, ls="--", alpha=0.85,
                 label=f"{EN_NAME.get(name, name)} MA20")
        states.append(r["状态"])
        idx = d60.index

    for ev in events:
        if ev[0] >= idx[0]:
            ax2.axvline(ev[0], color="#c9a227", lw=1.5, alpha=0.8)

    names_txt = " vs ".join(nm for nm, _, _ in peers)
    ax2.set_title(
        T(f"Panel 2  {names_txt} 近{n}个交易日（{idx[0]:%Y-%m-%d} 归一）："
          f"{' / '.join(states)}",
          f"Panel 2  {' vs '.join(EN_NAME.get(nm, nm) for nm, _, _ in peers)}, "
          f"last {n} sessions (rebased {idx[0]:%Y-%m-%d}): "
          f"{' / '.join(r['state_en'] for _, _, r in peers)}"),
        fontsize=11.5, loc="left")
    ax2.set_ylabel(T(f"归一（{idx[0]:%Y-%m-%d}=100）", f"Rebased ({idx[0]:%m-%d}=100)"))
    ax2.legend(loc="upper right", fontsize=9, ncol=3, frameon=False)
    ax2.grid(alpha=0.22, ls=":")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax2.xaxis.set_major_locator(mdates.MonthLocator())

    plt.tight_layout()
    plt.savefig(out_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_path


def main():
    ap = argparse.ArgumentParser(description="只出诊断图")
    ap.add_argument("--api-key", default=os.getenv("FUYAO_API_KEY", ""))
    ap.add_argument("--years", type=float, default=2.0)
    ap.add_argument("--out", default="", help="输出png完整路径，优先级最高")
    ap.add_argument("--outdir", default="", help="输出目录，默认 ./report")
    ap.add_argument("--tag", default="", help="文件名后缀，如 20261209")
    ap.add_argument("--event", action="append", default=[],
                    metavar="YYYY-MM-DD:LABEL", help="叠加事件竖线，可多次")
    args = ap.parse_args()

    if not args.api_key:
        sys.exit("缺少 API Key：export FUYAO_API_KEY=... 或传 --api-key")

    end = datetime.now(CST)
    start = end - timedelta(days=int(args.years * 365))
    s_ms, e_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)

    print(f"[取数] {start:%Y-%m-%d} ~ {end:%Y-%m-%d}")
    codes = [c for c, _ in INDICES]
    dm, empty = fetch_indices(codes, args.api_key, s_ms, e_ms)
    if empty:
        print(f"[警告] 无数据：{empty}")

    need = ["000300.SH", "000905.SH", "399006.SZ"]
    miss = [c for c in need if c not in dm]
    if miss:
        sys.exit(f"缺少必要指数数据：{miss}")

    by_name = {}
    for tc, name in INDICES:
        df = dm.get(tc)
        if df is None or len(df) < 30:
            print(f"[警告] {name}（{tc}）无足够数据，已跳过")
            continue
        by_name[name] = attach_state_en(diagnose(name, df))

    print("[诊断] " + " | ".join(
        f"{n} {r['状态']} {r['三维评分']:+.1f}" for n, r in by_name.items()))
    print(f"[字体] {'中文字体 ' + CJK if CJK else '无中文字体，使用英文标签'}")

    events = parse_events(args.event)

    outdir = args.outdir or REPORT_DIR
    os.makedirs(outdir, exist_ok=True)
    tag = args.tag or f"{end:%Y%m%d}"
    out = args.out or os.path.join(outdir, f"regime_{tag}.png")
    draw(dm, by_name, events, out)
    print(f"[输出] {out}")


if __name__ == "__main__":
    main()
