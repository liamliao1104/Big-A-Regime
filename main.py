#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
main.py —— A股趋势诊断编排器

一次取数，同时产出两份产物并推送到飞书：
    report/regime_YYYYMMDD.md    结构化诊断报告（人读 + 机器解析）
    report/regime_YYYYMMDD.png   双面板诊断图

五步：取指数K线 → 拉全市场宽度 → 写报告 → 出图 → 推送飞书。
宽度是增强项，dump 失败只降置信度，不中断流程。

为什么需要它
------------
各模块都能独立运行，但各自会取一次数。盘中行情在变时，两份产物可能对不上
同一个收盘价——报告写 4013.84，图上的最后一个点却是 4015.2。
编排器只取一次，两份产物共用同一份数据。

它不复制任何计算逻辑：取数用 data.fuyao，诊断用 analysis.regime，
报告用 report.markdown，绘图用 report.chart，推送用 notify.feishu。

用法
----
    python main.py
    python main.py --years 1.5 --outdir ./report
    python main.py --event "2026-11-27:国务院常务会议政策底"
    python main.py --no-width          # 不拉全市场dump，快跑一次
    python main.py --no-push           # 只出产物，不推飞书
    python main.py --chat-name "Sequoia-X" --no-image
    python main.py --width-only        # 只自检宽度链路
    python main.py --json out.json     # 额外输出 JSON

单独运行（不需要联动时）
    python main.py --no-chart --no-push                    # 只出 md
    python -m big_a_regime.report.chart                    # 只出图
    python -m big_a_regime.notify.feishu --chat-name 群名   # 只推最新产物
"""

import argparse
import json
import os
import sys
import traceback
from datetime import datetime, timedelta

from big_a_regime.analysis.regime import (build_results, weighted_summary,
                                          width_stats, width_verdict)
from big_a_regime.core.config import CST, DATA_DIR, INDICES, REPORT_DIR
from big_a_regime.data.fuyao import fetch_indices, load_market_cache, validate_api_key
from big_a_regime.notify.feishu import push
from big_a_regime.report.chart import attach_state_en, draw, parse_events
from big_a_regime.report.markdown import render_markdown


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-key", default=os.getenv("FUYAO_API_KEY", ""))
    ap.add_argument("--years", type=float, default=2.0, help="回溯年数，默认2年（≥2年才够MA250）")
    ap.add_argument("--outdir", default=REPORT_DIR)
    ap.add_argument("--tag", default="", help="文件名后缀，默认 YYYYMMDD")
    ap.add_argument("--event", action="append", default=[],
                    metavar="YYYY-MM-DD:LABEL", help="图上叠加事件竖线，可多次")
    ap.add_argument("--json", metavar="PATH", help="额外输出JSON")
    ap.add_argument("--no-chart", action="store_true", help="只出报告不出图")
    ap.add_argument("--no-width", action="store_true", help="跳过全市场宽度（省一次 dump 下载）")
    ap.add_argument("--width-cache", default=DATA_DIR,
                    help="全市场日线缓存目录，默认 ./data")
    ap.add_argument("--force-full-width", action="store_true", help="强制重下10年全量 dump")
    ap.add_argument("--width-only", action="store_true",
                    help="只自检宽度链路（dump下载+统计），不跑指数诊断")
    # 推送参数
    ap.add_argument("--no-push", action="store_true", help="只出报告和图，不推送到飞书")
    tgt = ap.add_mutually_exclusive_group(required=False)
    tgt.add_argument("--chat-id", default="", help="飞书群 chat_id（oc_xxx）")
    tgt.add_argument("--chat-name", default="", help="飞书群名称，自动解析 chat_id")
    tgt.add_argument("--user-id", default="", help="私聊对方 open_id（ou_xxx）")
    ap.add_argument("--no-image", action="store_true", help="只推报告，不推图")
    ap.add_argument("--file-md", action="store_true", help="md 作为附件发送")
    ap.add_argument("--webhook", default="", help="群自定义机器人 Webhook")
    ap.add_argument("--secret", default="", help="群机器人开启「签名校验」时填 secret")
    ap.add_argument("--keyword", default="", help="群机器人开启「自定义关键词」时填关键词")
    ap.add_argument("--app-id", default="", help="飞书自建应用 app_id")
    ap.add_argument("--app-secret", default="", help="飞书自建应用 app_secret")
    ap.add_argument("--lark-cli", default=None, help="lark-cli 可执行文件路径")
    ap.add_argument("--as", dest="as_ident", default="user", choices=["user", "bot"],
                    help="lark-cli 模式下的发送身份")
    ap.add_argument("--dry-run", action="store_true", help="只预览推送，不实际发送")
    args = ap.parse_args()

    args.api_key = validate_api_key(args.api_key)

    if args.width_only:                          # 独立自检：宽度链路出问题时先跑这个
        try:
            print(f"[自检] 缓存目录：{args.width_cache}")
            market, note = load_market_cache(args.api_key, args.width_cache,
                                             force_full=args.force_full_width)
            print(f"[自检] {note}")
            w = width_stats(market)
            if w:
                print(f"[自检] 宽度统计：{w}")
                print(f"[自检] 判定：{width_verdict(w)}")
            else:
                print("[自检] 样本不足，宽度统计返回 None（有效标的<50 或 交易日<21）")
        except Exception as e:                   # noqa: BLE001
            print(f"[自检] 失败：{type(e).__name__}: {e}")
            traceback.print_exc()
        return

    if args.years < 1.5:
        print("[提醒] 回溯不足1.5年，MA250 会退化为近似值")

    end = datetime.now(CST)
    start = end - timedelta(days=int(args.years * 365))
    s_ms, e_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)

    # ---------- 1. 取数（全流程仅此一次） ----------
    print(f"[1/5 取数] {start:%Y-%m-%d} ~ {end:%Y-%m-%d}，{len(INDICES)} 只指数")
    datamap, empty = fetch_indices([c for c, _ in INDICES],
                                   args.api_key, s_ms, e_ms)
    if empty:
        print(f"  [警告] 无数据：{empty}")

    need = {"000300.SH": "沪深300", "000905.SH": "中证500", "399006.SZ": "创业板指"}
    missing = [n for c, n in need.items() if c not in datamap]
    if missing:
        sys.exit(f"缺少必要指数数据，终止：{missing}")
    rest = [n for c, n in INDICES if c not in need and c not in datamap]
    if rest:
        print(f"  [警告] 以下指数无数据，本次跳过：{rest}")

    # ---------- 2. 市场宽度（独立增强项，失败不影响主流程） ----------
    width, width_note = None, ""
    if not args.no_width:
        try:
            print("[2/5 宽度] 拉取全市场日线...")
            market, note = load_market_cache(args.api_key, args.width_cache,
                                              force_full=args.force_full_width)
            width = width_stats(market)
            if width:
                print(f"[宽度] {note}，站上MA200 {width['pct_above_ma200']}%，"
                      f"涨跌 {width['adv']}/{width['dec']}")
            else:
                print(f"[宽度] {note}，样本不足，跳过")
        except Exception as e:                      # noqa: BLE001
            width_note = f"{type(e).__name__}: {e}"
            print(f"[宽度] 失败：{width_note}")
            print("       宽度是可选项，已降级为缺失；定位问题："
                  "python main.py --width-only")

    # ---------- 3. 诊断 + 报告 ----------
    results = build_results(datamap, width)
    g, gs = weighted_summary(results)

    meta = {"date": f"{end:%Y-%m-%d}", "start": f"{start:%Y-%m-%d}",
            "end": f"{end:%Y-%m-%d}", "generated": f"{end:%Y-%m-%d %H:%M}",
            "weighted": g, "weighted_state": gs, "width": width,
            "width_note": width_note}

    os.makedirs(args.outdir, exist_ok=True)
    tag = args.tag or f"{end:%Y%m%d}"

    md_path = os.path.join(args.outdir, f"regime_{tag}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_markdown(results, meta))
    print(f"[3/5 报告] {md_path}")

    for r in results:
        print(f"  {r['指数']}: {r['状态']}  评分 {r['三维评分']:+.2f}  "
              f"收盘 {r['最新收盘']:.2f}  距年高 {r['距一年高点%']:+.1f}%")
    if g is not None:
        print(f"  加权分 {g:+.2f} → {gs}")

    # ---------- 4. 出图 ----------
    png_path = os.path.join(args.outdir, f"regime_{tag}.png")
    if args.no_chart:
        print("[4/5 出图] 已跳过（--no-chart）")
    else:
        by_name = {r["指数"]: attach_state_en(r) for r in results}
        draw(datamap, by_name, parse_events(args.event), png_path)
        print(f"[4/5 出图] {png_path}")

    # ---------- 5. 推送飞书 ----------
    if args.no_push:
        print("[5/5 推送] 已跳过（--no-push）")
    else:
        print("[5/5 推送] 推送到飞书...")
        lark_args = argparse.Namespace(
            outdir=args.outdir,
            tag=tag,
            chat_id=args.chat_id,
            chat_name=args.chat_name,
            user_id=args.user_id,
            file_md=args.file_md,
            no_image=args.no_image or args.no_chart,
            as_ident=args.as_ident,
            lark_cli=args.lark_cli,
            app_id=args.app_id,
            app_secret=args.app_secret,
            webhook=args.webhook,
            secret=args.secret,
            keyword=args.keyword,
            dry_run=args.dry_run,
        )
        push(lark_args)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"generated_at": end.isoformat(), "meta": meta, "results": results},
                      f, ensure_ascii=False, indent=2)
        print(f"[输出] {args.json}")

    print(f"\n完成：{os.path.basename(md_path)}"
          + (f" + {os.path.basename(png_path)}" if not args.no_chart else "")
          + f" → {args.outdir}")


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
