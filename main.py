#!/usr/bin/env python3
"""南京活动获取中心 · 统一入口。

用法:
  python3 main.py                      # 采集全部启用来源，输出 data/latest.json / latest.md / report.html
  python3 main.py --push               # 采集并把新增「周末/节假日 + 免费」活动推送到企业微信
  python3 main.py --dry-run            # 预览推送内容与新增活动，不实际发送
  python3 main.py --sources jsggwhy,bilibili
"""
from __future__ import annotations

import argparse
import json
import sys

from pipeline import classify, collect, load_config, save_outputs
from wecom import load_state, push


def main() -> int:
    ap = argparse.ArgumentParser(description="南京活动获取中心")
    ap.add_argument("--push", action="store_true", help="推送新增活动到企业微信")
    ap.add_argument("--dry-run", action="store_true", help="预览推送内容但不发送")
    ap.add_argument("--sources", help="仅运行指定来源 key（逗号分隔）")
    ap.add_argument("--no-html", action="store_true", help="不生成 report.html")
    args = ap.parse_args()

    cfg = load_config()
    enabled = {s.strip() for s in args.sources.split(",")} if args.sources else None
    events, statuses = collect(cfg, enabled)
    buckets = classify(events, cfg)
    out = save_outputs(events, buckets, statuses, cfg, write_html=not args.no_html)

    print("=== 数据源状态 ===")
    for s in statuses:
        print(f"  {s['key']:<14} {s['mode']:<9} {s['count']:>3} 条  {s['note']}")
    print(f"\n=== 去重后 {len(events)} 场 ===")
    print(f"  周末/节假日 + 免费 : {len(buckets['weekend_free'])}")
    print(f"  免费但非周末/节假日: {len(buckets['weekday_free'])}")
    print(f"  周末收费/待核实    : {len(buckets['weekend_paid'])}")
    print(f"  Markdown: {out['bytes']} 字节 -> data/latest.md")

    state = load_state(cfg)
    pushed = set(state["pushed_event_ids"])
    new_ids = sorted({e.id for e in buckets["weekend_free"]} - pushed)
    print(f"  已推送记录: {len(pushed)} 条；本次新增待推: {len(new_ids)} 条 {new_ids}")

    if args.push or args.dry_run:
        push_md = save_outputs(events, buckets, statuses, cfg, skip_ids=pushed,
                               write_html=False, write_md=False)["markdown"]
        res = push(push_md, new_ids, cfg, dry_run=args.dry_run)
        print("\n=== 推送结果 ===")
        print(json.dumps(res, ensure_ascii=False))
        if res["status"] == "error":
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
