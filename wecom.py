"""企业微信 webhook 推送：4096 字节限制、失败自动重试一次、已推送活动去重。"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEGACY_STATE = Path("/workspace/.huodongxing_pushed.json")


def load_state(cfg: dict) -> dict:
    path = ROOT / cfg["wecom"]["state_file"]
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    if LEGACY_STATE.exists():
        shutil.copyfile(LEGACY_STATE, path)
        return json.loads(path.read_text(encoding="utf-8"))
    return {"last_push_date": "", "pushed_event_ids": []}


def save_state(cfg: dict, state: dict) -> None:
    path = ROOT / cfg["wecom"]["state_file"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def push(content: str, new_ids: list[str], cfg: dict, dry_run: bool = False) -> dict:
    wcfg = cfg["wecom"]
    b = len(content.encode("utf-8"))
    if b > wcfg["max_bytes"]:
        return {"status": "error", "reason": f"内容 {b} 字节超出 {wcfg['max_bytes']} 字节上限"}
    if not new_ids:
        return {"status": "skipped", "reason": "无新增「周末/节假日 + 免费」活动", "bytes": b}
    if dry_run:
        return {"status": "dry_run", "new_ids": new_ids, "bytes": b}

    webhook = os.environ.get("WECOM_WEBHOOK") or wcfg.get("webhook", "")
    m = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", webhook.strip())
    if m:
        webhook = os.environ.get(m.group(1), "")
    if not webhook or "qyapi.weixin.qq.com" not in webhook:
        return {"status": "error", "reason": "未配置企业微信 webhook，请设置环境变量 WECOM_WEBHOOK", "bytes": b}

    payload = json.dumps({"msgtype": "markdown", "markdown": {"content": content}},
                         ensure_ascii=False).encode("utf-8")
    last_err = ""
    for attempt in range(1, wcfg.get("max_retries", 2) + 1):
        try:
            req = urllib.request.Request(webhook, data=payload,
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                res = json.loads(r.read().decode("utf-8"))
            if res.get("errcode") == 0:
                state = load_state(cfg)
                state["pushed_event_ids"] = sorted(set(state["pushed_event_ids"]) | set(new_ids))
                state["last_push_date"] = time.strftime("%Y-%m-%d")
                save_state(cfg, state)
                return {"status": "ok", "attempt": attempt, "response": res,
                        "new_ids": new_ids, "bytes": b}
            last_err = str(res)
        except Exception as e:
            last_err = repr(e)
        if attempt < wcfg.get("max_retries", 2):
            time.sleep(2)
    return {"status": "error", "reason": last_err, "bytes": b}
