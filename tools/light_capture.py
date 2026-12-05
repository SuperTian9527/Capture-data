#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""轻量保底抓取：集合竞价成交额（腾讯行情）。

只做一件事：抓上证指数 / 创业板指 / 科创综指 当日 09:30 首根分时的成交额，
即集合竞价撮合量。数据源是腾讯公开接口，纯 GET、不需要签名，任何能上网的
环境都能跑（GitHub Actions、云函数、手机 Termux 都行）。

用法：
    python light_capture.py                 # 抓今天（北京时间）
    python light_capture.py --date 2026-12-08
    python light_capture.py --out data/capture

输出：
    <out>/<日期>.json  {"date": "...", "captured_at": "...", "auction": {...}}

返回码：0 表示成功（哪怕部分指数缺失）；2 表示全部失败。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
REFERER = "https://gu.qq.com/"

INDEXES = [
    ("上证指数", "sh000001"),
    ("创业板指", "sz399006"),
    ("科创综指", "sh000680"),
]

API = "https://web.ifzq.gtimg.cn/appstock/app/day/query?code={code}"


def beijing_today() -> str:
    """按 UTC+8 取日期，避免 GitHub Runner（UTC）跨日。"""
    now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)
    return now.strftime("%Y-%m-%d")


def fetch_json(url: str, retries: int = 3, timeout: int = 15) -> dict:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": REFERER})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"抓取失败: {url} -> {last}")


def auction_amount(payload: dict, code: str, date: str) -> float | None:
    """从 day/query 返回里取指定日期的 09:30 首根成交额（亿元）。"""
    node = (payload.get("data") or {}).get(code) or {}
    days = node.get("data") or []
    if isinstance(days, dict):  # 兼容少数返回结构是 dict 的情况
        days = [{"date": k, "data": v} for k, v in days.items()]
    wanted = date.replace("-", "")
    for item in days:
        if str(item.get("date")) != wanted:
            continue
        rows = item.get("data") or []
        if not rows:
            return None
        first = str(rows[0]).split()
        if len(first) < 4:
            return None
        return round(float(first[3]) / 1e8, 2)  # 元 -> 亿元
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="抓取三大指数集合竞价成交额")
    ap.add_argument("--date", default=None, help="日期 YYYY-MM-DD，默认按北京时间取今天")
    ap.add_argument("--out", default=os.path.join("data", "capture"), help="输出目录")
    args = ap.parse_args(argv)

    date = args.date or beijing_today()
    result: dict[str, float | None] = {}
    errors: dict[str, str] = {}

    for name, code in INDEXES:
        try:
            payload = fetch_json(API.format(code=code))
            result[name] = auction_amount(payload, code, date)
            if result[name] is None:
                errors[name] = "未找到当日 09:30 数据（未开盘或非交易日？）"
        except Exception as exc:  # noqa: BLE001
            result[name] = None
            errors[name] = str(exc)

        ok = {k: v for k, v in result.items() if v is not None}
    if not ok:
        # 三种指数都没拿到数据：区分"非交易日"与"真的失败了"
        not_trading = all("未找到当日" in (errors.get(name) or "") for name in result)
        if not_trading:
            print(f"[light_capture] {date} 非交易日（或尚未开盘），跳过写入")
            return 0
        print(f"[light_capture] {date} 全部抓取失败（网络或接口异常），未写入", file=sys.stderr)
        for name, msg in errors.items():
            print(f"  ! {name}: {msg}", file=sys.stderr)
        return 2

    doc = {
        "date": date,
        "captured_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "auction": result,
        "errors": errors,
        "source": "tencent:web.ifzq.gtimg.cn/appstock/app/day/query",
    }

    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"{date}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)

    print(f"[light_capture] {date} -> {path}")
    for name, _ in INDEXES:
        value = result.get(name)
        print(f"  {name}: {value if value is not None else '缺失'}")
    if errors:
        for name, msg in errors.items():
            print(f"  ! {name}: {msg}", file=sys.stderr)

    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
