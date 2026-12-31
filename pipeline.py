"""汇总、去重、筛选（周末/节假日 + 免费 + 线下）与输出渲染。"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from fetchers import FETCHERS, Event, load_seed, seed_events

ROOT = Path(__file__).resolve().parent


def load_config() -> dict:
    return yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))


def holiday_set(cfg: dict) -> set[date]:
    days: set[date] = set()
    for h in cfg.get("holidays", []):
        d = date.fromisoformat(h["start"])
        end = date.fromisoformat(h["end"])
        while d <= end:
            days.add(d)
            d += timedelta(days=1)
    return days


def canonical_url(url: str) -> str:
    return re.sub(r"[?#].*$", "", url or "").rstrip("/")


def norm_title(title: str) -> str:
    return re.sub(r"[\s\W_]+", "", (title or "").lower())


def dedup(events: list[Event]) -> list[Event]:
    by_url: dict[str, Event] = {}
    by_title: dict[tuple[str, str], Event] = {}
    result: list[Event] = []
    for ev in events:
        u = canonical_url(ev.url)
        k = (norm_title(ev.title), ev.start_date)
        old = by_url.get(u) or by_title.get(k)
        if old is None:
            by_url[u] = ev
            by_title[k] = ev
            result.append(ev)
            continue
        # 合并：live 优先于 seed；补齐空字段
        if ev.mode == "live" and old.mode == "seed":
            old.mode = "live"
            old.venue = ev.venue or old.venue
            old.fee = ev.fee or old.fee
            old.free = ev.free if ev.free != "unverified" else old.free
            old.source = ev.source
            old.url = ev.url or old.url
        else:
            if not old.venue and ev.venue:
                old.venue = ev.venue
            if not old.fee and ev.fee:
                old.fee = ev.fee
            if old.free == "unverified" and ev.free != "unverified":
                old.free = ev.free
                old.fee = ev.fee
    return result


def is_weekend_or_holiday(ev: Event, holidays: set[date]) -> bool:
    if not ev.start_date:
        return False
    # 明确标注仅工作日举办的系列（如 1/5–1/29 周二~周五观影）
    if any(k in (ev.date_text + " " + ev.note) for k in ("周二~周五", "仅工作日", "全为工作日")):
        return False
    try:
        s = date.fromisoformat(ev.start_date)
        e = date.fromisoformat(ev.end_date or ev.start_date)
    except ValueError:
        return False
    if (e - s).days > 180:
        e = s
    d = s
    while d <= e:
        if d.weekday() >= 5 or d in holidays:
            return True
        d += timedelta(days=1)
    return False


def collect(cfg: dict, enabled: set[str] | None = None) -> tuple[list[Event], list[dict]]:
    """按 sources.yaml 顺序采集；被拦截/未启用的来源用已核实种子快照补齐。"""
    events: list[Event] = []
    statuses: list[dict] = []
    seed_kind_map = {"official": "extra"}
    for src in cfg["sources"]:
        key = src["key"]
        if not src.get("enabled", False):
            statuses.append({"key": key, "mode": "disabled", "count": 0, "note": src.get("note", "")})
            continue
        if enabled and key not in enabled:
            continue
        if src.get("mode") == "seed":
            seed_evs = seed_events({seed_kind_map.get(key, key)})
            events.extend(seed_evs)
            statuses.append({"key": key, "mode": "seed", "count": len(seed_evs),
                             "note": src.get("note", "已核验快照")})
            continue
        if key in FETCHERS:
            evs, st = FETCHERS[key](src)
            seed_evs = seed_events({key})
            if st["mode"] in ("blocked", "error") or (not evs and seed_evs):
                evs = seed_evs
                st["count"] = len(seed_evs)
                st["note"] += f"；已核实快照补齐 {len(seed_evs)} 条"
        else:
            evs, st = [], {"key": key, "mode": "disabled", "count": 0, "note": "未实现采集器"}
        events.extend(evs)
        statuses.append(st)
    return dedup(events), statuses


def classify(events: list[Event], cfg: dict) -> dict[str, list[Event]]:
    hol = holiday_set(cfg)
    buckets = {"weekend_free": [], "weekday_free": [], "weekend_paid": [], "other": []}
    for ev in events:
        wk = is_weekend_or_holiday(ev, hol)
        if wk and ev.free == "yes":
            buckets["weekend_free"].append(ev)
        elif not wk and ev.free == "yes":
            buckets["weekday_free"].append(ev)
        elif wk and ev.free in ("no", "unverified"):
            buckets["weekend_paid"].append(ev)
        else:
            buckets["other"].append(ev)
    for k in ("weekend_free", "weekday_free", "weekend_paid", "other"):
        buckets[k].sort(key=lambda e: (e.start_date or "9999", e.title))
    return buckets


def render_markdown(buckets: dict[str, list[Event]], cfg: dict, statuses: list[dict],
                    skip_ids: set[str] | None = None) -> str:
    skip_ids = skip_ids or set()
    wf = [e for e in buckets["weekend_free"] if e.id not in skip_ids]
    today = datetime.now().strftime("%m/%d")
    lines = [
        f"# 南京活动速递（{today}）",
        "> 条件：法定节假日/周末 + 页面显示「免费」+ 线下；票价「¥0-XXXX」与未标票价均不计入免费",
        "",
        f"## 节假日/周末 + 免费（{len(wf)} 场，按日期升序）",
        "",
    ]
    if wf:
        for i, ev in enumerate(wf, 1):
            lines.append(f"**{i}. {ev.title}**")
            lines.append(f"时间：{ev.date_text or ev.start_date}｜地点：{ev.venue}")
            lines.append(f"票价：{ev.fee}｜来源：{ev.source}")
            lines.append(f"[活动链接]({ev.url})")
            lines.append("")
    else:
        lines.append("暂无新增场次。")
        lines.append("")

    wd = [e for e in buckets["weekday_free"] if e.id not in skip_ids]
    lines.append("## 免费但非节假日/周末")
    lines.append("")
    if wd:
        for ev in wd:
            lines.append(f"- {ev.date_text or ev.start_date} {ev.title}｜{ev.venue}｜[链接]({ev.url})")
    else:
        lines.append("暂无。")
    lines.append("")

    wp = [e for e in buckets["weekend_paid"] if e.id not in skip_ids]
    lines.append("## 节假日/周末但收费（或票价待核实）")
    lines.append("")
    if wp:
        brief = "；".join(f"{e.date_text or e.start_date} {e.title[:18]}（{e.fee[:12]}）" for e in wp[:8])
        lines.append(brief + ("…" if len(wp) > 8 else ""))
    else:
        lines.append("无。")
    lines.append("")
    used_sources = list(dict.fromkeys(s["key"] for s in statuses if s["mode"] in ("live", "seed")))
    lines.append(f"数据来源：{', '.join(used_sources)}")
    content = "\n".join(lines)
    max_bytes = cfg["wecom"]["max_bytes"]
    if len(content.encode("utf-8")) > max_bytes:
        # 超长时优先缩减收费提示
        while len(content.encode("utf-8")) > max_bytes and "；" in content:
            content = content.replace("；", "、", 1)
    return content


def render_html(events: list[Event], buckets: dict[str, list[Event]], statuses: list[dict], cfg: dict) -> str:
    esc = html.escape
    tag_free = '<span class="tag free">周末+免费</span>'
    tag_wait = '<span class="tag warn">待核实/收费</span>'

    def row(ev: Event) -> str:
        tag = tag_free if (ev.free == "yes" and is_weekend_or_holiday(ev, holiday_set(cfg))) else (
            "" if ev.free == "yes" else tag_wait)
        return (f"<tr><td>{esc(ev.date_text or ev.start_date)}</td>"
                f"<td><a href='{esc(ev.url)}' target='_blank'>{esc(ev.title)}</a> {tag}</td>"
                f"<td>{esc(ev.venue)}</td><td>{esc(ev.fee)}</td>"
                f"<td>{esc(ev.source)}</td><td>{'实时' if ev.mode == 'live' else '快照'}</td></tr>")

    all_rows = "\n".join(row(e) for e in events)
    status_rows = "\n".join(
        f"<tr><td><code>{esc(s['key'])}</code></td><td>{esc(s['mode'])}</td>"
        f"<td>{s['count']}</td><td>{esc(s['note'])}</td></tr>" for s in statuses)
    wf = len(buckets["weekend_free"])
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>南京活动获取中心</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#1f2430;--muted:#6b7280;--line:#e5e7eb;--accent:#0f766e}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1280px;margin:0 auto;padding:26px 16px 56px}}h1{{font-size:23px;margin:0 0 6px}}h2{{font-size:17px;margin:26px 0 10px;padding-left:10px;border-left:4px solid var(--accent)}}
.sub{{color:var(--muted);font-size:13px;margin:0 0 18px}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:13px}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}th{{background:#f9fafb;white-space:nowrap}}
tr:last-child td{{border-bottom:0}}.tag{{display:inline-block;font-size:11px;padding:1px 7px;border-radius:999px;white-space:nowrap}}
.tag.free{{background:#ecfdf5;color:#047857;border:1px solid #a7f3d0}}.tag.warn{{background:#fffbeb;color:#b45309;border-color:#fde68a}}
a{{color:var(--accent);text-decoration:none}}a:hover{{text-decoration:underline}}code{{background:#f3f4f6;padding:1px 5px;border-radius:4px;font-size:12px}}
.note{{color:var(--muted);font-size:13px;margin-top:12px}}
.stats{{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:14px}}.stat{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 16px;min-width:150px}}
.stat b{{display:block;font-size:22px;color:var(--accent)}}
</style></head><body><div class="wrap">
<h1>南京活动获取中心</h1>
<p class="sub">整合活动行（hdx-research / huodongxing-cli）、江苏公共文化云、Bilibili 会员购（anime-con-radar）、AIEventNow（AI-Event-Radar）、南京官方源 · 生成于 {datetime.now().strftime('%Y-%m-%d %H:%M')}</p>
<div class="stats"><div class="stat"><b>{len(events)}</b>去重后活动</div><div class="stat"><b>{wf}</b>周末/节假日 + 免费</div>
<div class="stat"><b>{len(buckets['weekday_free'])}</b>免费但工作日</div><div class="stat"><b>{len(buckets['weekend_paid'])}</b>周末收费/待核实</div></div>
<h2>一、数据源运行状态</h2>
<table><tr><th>来源 key</th><th>模式</th><th>条数</th><th>说明</th></tr>{status_rows}</table>
<h2>二、全部南京活动（按日期升序，含链接与来源）</h2>
<table><tr><th>日期</th><th>活动</th><th>地点</th><th>票价 / 条件</th><th>来源</th><th>数据</th></tr>{all_rows}</table>
<p class="note">免费判定严格执行「页面显示免费才算免费」；¥0-XXXX、未标票价、暂停售卖均标为待核实。活动行直连被 WAF 拦截时自动使用已逐条核验的快照，并在上表标注为「快照」。</p>
</div></body></html>"""


def save_outputs(events: list[Event], buckets: dict, statuses: list[dict], cfg: dict,
                 skip_ids: set[str] | None = None, write_html: bool = True,
                 write_md: bool = True) -> dict:
    data_dir = ROOT / "data"
    data_dir.mkdir(exist_ok=True)
    md = render_markdown(buckets, cfg, statuses, skip_ids)
    if write_md:
        (data_dir / "latest.json").write_text(json.dumps({
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "statuses": statuses,
            "events": [e.to_dict() for e in events],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        (data_dir / "latest.md").write_text(md, encoding="utf-8")
    if write_html:
        (ROOT / "report.html").write_text(render_html(events, buckets, statuses, cfg), encoding="utf-8")
    return {"markdown": md, "bytes": len(md.encode("utf-8"))}
