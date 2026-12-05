#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""轻量保底抓取：集合竞价成交额（腾讯行情）。

只做一件事：抓上证指数 / 创业板指 / 科创综指 当日 09:30 首根分时的成交额，
即集合竞价撮合量。纯 GET、不需要签名。

输出（按月归档，一个月一个文件）：
    <out>/<YYYY-MM>.json  {"2026-12-04": {"上证指数": 88.87, ...}}
同一天重复跑内容一致时跳过，不产生提交。

返回码：0 = 成功或非交易日；2 = 三个指数全部抓取失败。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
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
    node = (payload.get("data") or {}).get(code) or {}
    days = node.get("data") or []
    if isinstance(days, dict):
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
    ap.add_argument("--date", default=None, help="日期 YYYY-MM-DD，默认北京时间今天")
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
        not_trading = all("未找到当日" in (errors.get(name) or "") for name in result)
        if not_trading:
            print(f"[light_capture] {date} 非交易日（或尚未开盘），跳过写入")
            return 0
        print(f"[light_capture] {date} 全部抓取失败，未写入", file=sys.stderr)
        for name, msg in errors.items():
            print(f"  ! {name}: {msg}", file=sys.stderr)
        return 2

    month_key = date[:7]  # 2026-12
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, f"{month_key}.json")
    book: dict = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                book = loaded
        except (OSError, ValueError):
            book = {}

    entry = {name: value for name, value in result.items() if value is not None}
    if book.get(date) == entry:
        print(f"[light_capture] {date} 与 {path} 已有记录一致，无需改动")
        return 0

    book[date] = entry
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({k: book[k] for k in sorted(book)}, fh, ensure_ascii=False, indent=2, sort_keys=False)

    print(f"[light_capture] {date} -> {path}")
    for name, _ in INDEXES:
        value = result.get(name)
        print(f"  {name}: {value if value is not None else '缺失'}")
    if errors:
        for name, msg in errors.items():
            print(f"  ! {name}: {msg}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
