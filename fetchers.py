"""南京活动获取项目 · 各来源采集器。

每个 fetch_* 函数返回 (list[Event], status_dict)，不抛异常中断整体流程。
直连受阻的来源由 data/verified_seed.json 中的已核实快照兜底，并在状态中如实标注。
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")


@dataclass
class Event:
    id: str
    title: str
    date_text: str
    start_date: str
    end_date: str
    time_text: str
    venue: str
    fee: str
    free: str            # yes / no / unverified
    source: str
    source_key: str
    url: str
    mode: str = "live"   # live / seed
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def http_get(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/json,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def http_post(url: str, data: dict, referer: str = "", timeout: int = 20) -> str:
    body = urllib.parse.urlencode(data).encode()
    headers = {"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded",
               "X-Requested-With": "XMLHttpRequest"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_date_text(text: str, today: datetime | None = None) -> tuple[str, str]:
    """从 '1/16 周六 15:00-17:00' / '2027-01-05~2027-01-29' / '1/22–24' 提取起止日期。"""
    today = today or datetime.now()
    iso = re.findall(r"(\d{4})-(\d{2})-(\d{2})", text)
    if iso:
        start = f"{iso[0][0]}-{iso[0][1]}-{iso[0][2]}"
        end = f"{iso[1][0]}-{iso[1][1]}-{iso[1][2]}" if len(iso) > 1 else start
        return start, end

    m = re.search(r"(\d{1,2})\s*[/月]\s*(\d{1,2})", text)
    if not m:
        return "", ""
    month, day = int(m.group(1)), int(m.group(2))
    year = today.year + (1 if (month, day) < (today.month, today.day) else 0)
    start = f"{year:04d}-{month:02d}-{day:02d}"
    end = start
    # 区间 '1/22–24' 或 '6/4–6'
    tail = text[m.end():]
    r = re.search(r"[-–~至]\s*(\d{1,2})(?!\s*[:：]|\d)", tail)
    if r:
        end_day = int(r.group(1))
        if end_day >= day:
            end = f"{year:04d}-{month:02d}-{end_day:02d}"
        else:  # 跨月
            next_year = year + (1 if month == 12 else 0)
            next_month = 1 if month == 12 else month + 1
            end = f"{next_year:04d}-{next_month:02d}-{end_day:02d}"
    return start, end


def classify_fee(fee: str) -> str:
    """严格口径：页面显示「免费」才算免费；¥0-XXXX 等标为待核实。"""
    f = (fee or "").strip()
    if not f or any(k in f for k in ("待核实", "待定", "暂停售卖", "未标票价", "费用未公布", "另行通知")):
        return "unverified"
    if re.search(r"¥\s*0\s*[-~–至]", f):
        return "unverified"
    has_price = bool(re.search(r"\d+\s*元", f)) or "¥" in f or "￥" in f
    if "免费" in f and "押金" not in f and not has_price:
        return "yes"
    if has_price or "押金" in f:
        return "no"
    return "unverified"


def load_seed() -> list[dict]:
    p = ROOT / "data" / "verified_seed.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def seed_events(kinds: set[str] | None = None) -> list[Event]:
    out = []
    for row in load_seed():
        if kinds and row.get("kind") not in kinds:
            continue
        start, end = parse_date_text(row["date"])
        out.append(Event(
            id=re.search(r"(\d+)", row["url"]).group(1) if re.search(r"(\d+)", row["url"]) else row["title"],
            title=row["title"],
            date_text=row["date"],
            start_date=start,
            end_date=end,
            time_text="",
            venue=row["venue"],
            fee=row["fee"],
            free=classify_fee(row["fee"]),
            source=row["source"],
            source_key=row["kind"],
            url=row["url"],
            mode="seed",
            note="已逐条核验快照",
        ))
    return out


def _status(key: str, mode: str, count: int, note: str = "") -> dict:
    return {"key": key, "mode": mode, "count": count, "note": note}


def fetch_jsggwhy(cfg: dict) -> tuple[list[Event], dict]:
    """江苏公共文化云：POST 官方活动列表接口，按南京市 320100 筛选。"""
    api = cfg["api"]
    found: dict[str, dict] = {}
    last_err = ""
    for date_flag in ("1", "2"):  # 1=正在报名, 2=即将开始
        ok = False
        for attempt in range(3):
            try:
                raw = http_post(api, {
                    "cid": "-1", "area_id": "-1", "time": "-1", "agency_id": "-1",
                    "type": 2, "date": date_flag, "p": 0, "kwd": "",
                }, referer=cfg["url"])
                soup = BeautifulSoup(raw, "html.parser")
                for li in soup.select("li.swiper-slide"):
                    a = li.select_one(".active_title")
                    if not a:
                        continue
                    href = a.get("href", "")
                    m = re.search(r"/id/(\d+)", href)
                    if not m:
                        continue
                    ps = [p.get_text(" ", strip=True) for p in li.select(".active_content p")]
                    found[m.group(1)] = {
                        "id": m.group(1),
                        "title": a.get("title") or a.get_text(" ", strip=True),
                        "lines": ps,
                        "url": f"https://hd.jsggwhy.cn/index.php?s=/Home/Activity/activity/id/{m.group(1)}.html",
                    }
                ok = True
                break
            except Exception as e:
                last_err = repr(e)
                time.sleep(1)
        if not ok:
            return [], _status("jsggwhy", "error", 0, f"接口失败 {last_err}")
        time.sleep(0.2)

    events = []
    for item in found.values():
        joined = " ; ".join(item["lines"])
        dm = re.search(r"活动时间：([0-9\-~]+)", joined)
        date_text = dm.group(1) if dm else ""
        start, end = parse_date_text(date_text)
        venue_m = re.search(r"活动地点：([^;]+)", joined)
        venue = venue_m.group(1).strip() if venue_m else ""
        # 详情核实场次星期与费用（页面未明确写票价时严格标为 unverified）
        fee = "未标票价（公益预约，需核实）"
        weekdays = ""
        try:
            detail = BeautifulSoup(http_get(item["url"]), "html.parser")
            for s in detail(["script", "style"]):
                s.decompose()
            txt = detail.get_text(" ", strip=True)
            if "免费" in txt:
                fee = "免费"
            elif "收费" in txt or "票价" in txt:
                fee = "票价见详情页"
            wd = re.findall(r"\((周[一二三四五六日])\)", txt)
            if wd and len(set(wd)) == 1:
                weekdays = f"（{wd[0]}）"
        except Exception:
            pass
        events.append(Event(
            id="jsggwhy_" + item["id"], title=item["title"], date_text=date_text + weekdays,
            start_date=start, end_date=end, time_text="", venue=venue,
            fee=fee, free=classify_fee(fee), source="江苏公共文化云-活动预约",
            source_key="jsggwhy", url=item["url"], mode="live",
            note="仅工作日场次" if wd and len(set(wd)) == 1 and wd[0] not in ("周六", "周日") else "",
        ))
    return events, _status("jsggwhy", "live", len(events), "南京市 320100，POST 接口直连")


def fetch_bilibili(cfg: dict) -> tuple[list[Event], dict]:
    """Bilibili 会员购：复用 anime-con-radar 的 listV2 参数，按南京筛选。"""
    events = []
    try:
        for ptype in (1, 2, 3, 4):
            for page in (1, 2):
                params = {"version": "134", "page": page, "pagesize": 20,
                          "project_type": ptype, "platform": "web", "area": "0", "p_type": str(ptype)}
                raw = http_get(cfg["api"] + "?" + urllib.parse.urlencode(params))
                obj = json.loads(raw)
                if obj.get("errno") != 0:
                    break
                rows = obj.get("data", {}).get("result", []) or []
                for it in rows:
                    city = str(it.get("city_name") or "")
                    title = str(it.get("name") or "")
                    if "南京" not in city and "南京" not in title:
                        continue
                    pid = str(it.get("id") or "")
                    start = datetime.fromtimestamp(it["start_time"]).strftime("%Y-%m-%d") if it.get("start_time") else ""
                    end = datetime.fromtimestamp(it["end_time"]).strftime("%Y-%m-%d") if it.get("end_time") else start
                    price_low = it.get("price_low") or 0
                    price_high = it.get("price_high") or 0
                    fee = "票价待定" if not (price_low or price_high) else f"¥{price_low/100:g}-¥{price_high/100:g}"
                    events.append(Event(
                        id="bilibili_" + pid, title=title,
                        date_text=f"{start}~{end}" if end != start else start,
                        start_date=start, end_date=end, time_text="",
                        venue=str(it.get("venue_name") or "待公布"),
                        fee=fee, free=classify_fee(fee),
                        source="Bilibili 会员购（anime-con-radar 同源）",
                        source_key="bilibili",
                        url=f"https://show.bilibili.com/platform/detail.html?id={pid}",
                        mode="live",
                    ))
                if len(rows) < 20:
                    break
                time.sleep(0.4)
    except Exception as e:
        return events, _status("bilibili", "error", len(events), repr(e))
    return events, _status("bilibili", "live", len(events), "listV2 项目类型 1-4，按南京过滤")


def fetch_aieventnow(cfg: dict) -> tuple[list[Event], dict]:
    """AIEventNow 南京页：把 fuxiuht/AI-Event-Radar 的渠道城市扩展到南京。"""
    html = ""
    last_err = ""
    for attempt in range(2):
        try:
            html = http_get(cfg["url"], timeout=25)
            break
        except Exception as e:
            last_err = repr(e)
            time.sleep(1)
    if not html:
        return [], _status("aieventnow", "error", 0, last_err)
    soup = BeautifulSoup(html, "html.parser")
    events = []
    seen = set()
    for a in soup.find_all("a", href=re.compile(r"/e/[a-z0-9]+")):
        href = a.get("href")
        full = urllib.parse.urljoin(cfg["url"], href)
        if full in seen:
            continue
        seen.add(full)
        card = a
        for _ in range(4):
            if card.parent:
                card = card.parent
            text = card.get_text(" ", strip=True)
            if len(text) > 60:
                break
        raw_title = a.get_text(" ", strip=True)
        # 去掉前导日期时间与多余正文摘要，只保留活动名称
        title = re.sub(r"^\d{1,2}/\d{1,2}\s*(周[一二三四五六日])?\s*\d{1,2}:\d{2}\s*[\-–~—]\s*\d{1,2}/\d{1,2}\s*(?:\d{1,2}:\d{2})?\s*", "", raw_title)
        title = re.split(r"\s*\|\s*|\s{2,}", title)[0][:90].strip()
        if not title:
            continue
        dm = re.search(r"(\d{1,2}/\d{1,2})", raw_title)
        date_text = dm.group(1) if dm else ""
        start, end = parse_date_text(date_text)
        # AIEventNow 卡片常含「免费」等泛化词，票价一律按待核实处理，避免误判
        fee = "票价见报名页（需核实）"
        events.append(Event(
            id="aie_" + full.rstrip("/").split("/")[-1], title=title,
            date_text=date_text, start_date=start, end_date=end, time_text="",
            venue="见详情页", fee=fee, free=classify_fee(fee),
            source="AIEventNow·南京", source_key="aieventnow", url=full, mode="live",
            note="仅作线索发现，票价以报名页为准",
        ))
    return events, _status("aieventnow", "live", len(events), "aieventnow.com/city/nanjing")


def fetch_huodongxing(cfg: dict) -> tuple[list[Event], dict]:
    """活动行：直连优先；触发 rush-403/WAF 时标记 blocked，由种子快照兜底。"""
    try:
        html = http_get(cfg["url"])
    except Exception as e:
        return [], _status("huodongxing", "blocked", 0, f"直连异常 {e!r}")
    if any(k in html for k in ("rush-403", "rush-50x", "访问太快", "验证码", "极验")) or len(html) < 15000:
        return [], _status("huodongxing", "blocked", 0, "上游 WAF / rush-403 拦截")
    soup = BeautifulSoup(html, "html.parser")
    events = []
    for a in soup.find_all("a", href=re.compile(r"/event/\d+")):
        href = a.get("href")
        eid = re.search(r"/event/(\d+)", href).group(1)
        title = a.get_text(" ", strip=True)
        if not title or eid in {e.id for e in events}:
            continue
        events.append(Event(
            id=eid, title=title, date_text="", start_date="", end_date="",
            time_text="", venue="见详情页", fee="需进详情页核实", free="unverified",
            source="活动行", source_key="huodongxing",
            url="https://www.huodongxing.com" + href, mode="live",
            note="列表页信息，需逐条核实详情",
        ))
    return events, _status("huodongxing", "live", len(events), "直连列表页成功")


FETCHERS = {
    "huodongxing": fetch_huodongxing,
    "jsggwhy": fetch_jsggwhy,
    "bilibili": fetch_bilibili,
    "aieventnow": fetch_aieventnow,
}
