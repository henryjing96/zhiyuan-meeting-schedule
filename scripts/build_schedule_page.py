#!/usr/bin/env python3
"""Build a mobile-friendly static schedule page from the BAAI 2026 schedule."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.request import urlopen


SOURCE_URL = "https://2026.baai.ac.cn/schedule"
ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = ROOT / "index.html"


GROUP_TITLE_RE = re.compile(
    r"^(主题演讲|Session\s*\d|Keynote Session|专题报告|高端访谈|Panel\s*\d+|宏观层$|技术层$|应用层$)",
    re.IGNORECASE,
)


def clean_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    text = unescape(text)
    text = text.replace("\u200b", "").replace("\u200c", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def time_to_min(value: str) -> int:
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def minutes_between(start: str, end: str) -> int:
    return max(0, time_to_min(end) - time_to_min(start))


def parse_day(full_title: str) -> tuple[str, str, str]:
    left = full_title.split("|", 1)[0].strip()
    if "6月12日" in left:
        day_label = "6月12日"
        date = "2026-06-12"
    elif "6月13日" in left:
        day_label = "6月13日"
        date = "2026-06-13"
    else:
        day_label = left
        date = ""
    period = left.replace(day_label, "").strip() or "全天"
    return date, day_label, period


def fetch_schedule_html() -> str:
    with urlopen(SOURCE_URL, timeout=30) as response:
        return response.read().decode("utf-8", "ignore")


def parse_schedule(html: str) -> dict:
    block_pattern = re.compile(
        r'<ul class="scheduleday_wrapper themeborder ([^"]*)">(.*?)'
        r"(?=</ul>\s*<ul class=\"scheduleday_wrapper|</div></div></div></div>\s*<div class=\"footer_bar)",
        re.S,
    )
    blocks = block_pattern.findall(html)
    tracks: list[dict] = []
    events: list[dict] = []

    for track_index, (_, block) in enumerate(blocks, start=1):
        title_match = re.search(r"<h4[^>]*>(.*?)</h4>", block, re.S)
        if not title_match:
            continue

        full_title = clean_text(title_match.group(1))
        title_parts = [part.strip() for part in full_title.split("|", 1)]
        track_name = title_parts[1] if len(title_parts) > 1 else full_title
        date, day_label, period = parse_day(full_title)
        live_match = re.search(r'<a href="([^"]+)" title="直播链接"', block)
        live_url = live_match.group(1) if live_match else ""
        chairs = [
            clean_text(item)
            for item in re.findall(r"<h6[^>]*>(.*?)</h6>", block, re.S)
            if clean_text(item)
        ]

        track_id = f"track-{track_index:02d}"
        tracks.append(
            {
                "id": track_id,
                "date": date,
                "dayLabel": day_label,
                "period": period,
                "title": track_name,
                "fullTitle": full_title,
                "liveUrl": live_url,
                "chairs": chairs,
            }
        )

        raw_items: list[dict] = []
        for part in block.split('<div class="session_location themeborder">')[1:]:
            label_match = re.search(r'<div class="session_location_label">(.*?)</div>', part, re.S)
            if not label_match:
                continue
            label_text = clean_text(label_match.group(1))
            time_match = re.match(r"(\d{2}:\d{2})-(\d{2}:\d{2})\s*-\s*(.+)", label_text)
            if not time_match:
                continue
            speaker_matches = re.findall(
                r'<div class="session_location_content"[^>]*>(.*?)</div>', part, re.S
            )
            raw_items.append(
                {
                    "start": time_match.group(1),
                    "end": time_match.group(2),
                    "title": clean_text(time_match.group(3)),
                    "speakers": [clean_text(item) for item in speaker_matches if clean_text(item)],
                }
            )

        group_indexes: set[int] = set()
        for item_index, item in enumerate(raw_items):
            if not GROUP_TITLE_RE.search(item["title"]):
                continue
            start_min = time_to_min(item["start"])
            end_min = time_to_min(item["end"])
            has_child = any(
                other_index != item_index
                and time_to_min(other["start"]) >= start_min
                and time_to_min(other["end"]) <= end_min
                and (other["title"] != item["title"] or other["speakers"] != item["speakers"])
                for other_index, other in enumerate(raw_items)
            )
            if has_child:
                group_indexes.add(item_index)

        for item_index, item in enumerate(raw_items):
            start_min = time_to_min(item["start"])
            end_min = time_to_min(item["end"])
            containing_groups = [
                raw_items[group_index]
                for group_index in group_indexes
                if group_index != item_index
                and time_to_min(raw_items[group_index]["start"]) <= start_min
                and time_to_min(raw_items[group_index]["end"]) >= end_min
            ]
            containing_groups.sort(key=lambda group: minutes_between(group["start"], group["end"]))
            section = containing_groups[0]["title"] if containing_groups else ""
            is_group = item_index in group_indexes
            event_id = f"{track_id}-event-{item_index + 1:02d}"
            search_text = " ".join(
                [
                    day_label,
                    period,
                    track_name,
                    item["start"],
                    item["end"],
                    item["title"],
                    section,
                    " ".join(item["speakers"]),
                    " ".join(chairs),
                ]
            ).lower()
            events.append(
                {
                    "id": event_id,
                    "trackId": track_id,
                    "date": date,
                    "dayLabel": day_label,
                    "period": period,
                    "track": track_name,
                    "start": item["start"],
                    "end": item["end"],
                    "title": item["title"],
                    "speakers": item["speakers"],
                    "section": section,
                    "liveUrl": live_url,
                    "chairs": chairs,
                    "selectable": not is_group,
                    "isGroup": is_group,
                    "durationMinutes": minutes_between(item["start"], item["end"]),
                    "searchText": search_text,
                }
            )

    generated_at = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M UTC+8")
    return {
        "sourceUrl": SOURCE_URL,
        "generatedAt": generated_at,
        "timezone": "UTC+8",
        "tracks": tracks,
        "events": events,
    }


def render_html(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    template = r'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=5, user-scalable=yes">
  <title>智源大会 2026 可选活动时间线</title>
  <link rel="stylesheet" href="https://2023-assets.baai.ac.cn/2026assets-ac/assets/family/family-work.css?ver=1.2.0">
  <link rel="stylesheet" href="https://2023-assets.baai.ac.cn/2026assets-ac/assets/family/family-Poppins.css?ver=1.2.0">
  <style>
    :root {
      --bg: #ffffff;
      --surface: #ffffff;
      --surface-soft: #f7f8fb;
      --ink: #222222;
      --muted: #555555;
      --line: #dce0e0;
      --brand: #0d2946;
      --brand-2: #2857ff;
      --accent: #ff2d55;
      --danger: #c2410c;
      --danger-bg: #fff4ed;
      --shadow: 0 8px 24px rgba(0, 0, 0, 0.06);
      --radius: 5px;
      --tap: 34px;
      font-family: "Work Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", Helvetica, Arial, sans-serif;
    }

    * {
      box-sizing: border-box;
    }

    html {
      scroll-behavior: smooth;
    }

    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-size: 15px;
      letter-spacing: 0;
      overflow-x: hidden;
    }

    a {
      color: var(--brand-2);
      text-decoration: none;
    }

    a:hover {
      text-decoration: underline;
    }

    button,
    input {
      font: inherit;
    }

    button {
      min-height: var(--tap);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      background: var(--surface);
      color: var(--ink);
      cursor: pointer;
      transition: background 140ms ease, border-color 140ms ease, color 140ms ease, transform 140ms ease;
      white-space: nowrap;
    }

    button:hover {
      border-color: #aebbd0;
      background: #f8fbff;
    }

    button:active {
      transform: translateY(1px);
    }

    .page-shell {
      min-height: 100vh;
    }

    .topbar {
      position: sticky;
      top: 0;
      z-index: 30;
      border-bottom: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.98);
      backdrop-filter: blur(10px);
    }

    .topbar-inner {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 14px;
      align-items: center;
      width: min(1360px, calc(100% - 24px));
      margin: 0 auto;
      min-height: 52px;
    }

    .brand-link {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
      color: #000000;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 16px;
      font-weight: 700;
      white-space: nowrap;
    }

    .brand-link:hover {
      color: var(--accent);
      text-decoration: none;
    }

    .brand-link img {
      display: block;
      width: 102px;
      height: auto;
      flex: 0 0 auto;
    }

    .brand-copy {
      display: inline-flex;
      align-items: baseline;
      gap: 10px;
      min-width: 0;
    }

    .site-title {
      padding-left: 10px;
      border-left: 1px solid var(--line);
      color: var(--brand);
      font-size: 14px;
      font-weight: 700;
    }

    .app {
      width: min(1360px, calc(100% - 24px));
      margin: 10px auto 28px;
    }

    .controls {
      position: sticky;
      top: 52px;
      z-index: 20;
      padding: 8px;
      border: 1px solid var(--line);
      border-radius: 0 0 var(--radius) var(--radius);
      background: rgba(255, 255, 255, 0.96);
      backdrop-filter: blur(12px);
    }

    .control-grid {
      display: grid;
      grid-template-columns: minmax(220px, 1fr) auto;
      gap: 8px;
      align-items: center;
    }

    .tabs {
      display: flex;
      gap: 6px;
      align-items: center;
    }

    .tab-button {
      padding: 0 13px;
      border-color: #dce0e0;
      background: #ffffff;
      color: #000000;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 13px;
      font-weight: 700;
    }

    .tab-button.active {
      border-color: var(--accent);
      background: var(--accent);
      color: white;
    }

    .search-wrap {
      position: relative;
      min-width: 0;
    }

    .search-input {
      width: 100%;
      min-height: var(--tap);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      padding: 0 34px 0 10px;
      background: #ffffff;
      color: var(--ink);
      outline: none;
      font-size: 13px;
    }

    .search-input:focus {
      border-color: #999999;
      box-shadow: 0 0 0 2px rgba(255, 45, 85, 0.1);
    }

    .clear-search {
      position: absolute;
      top: 3px;
      right: 3px;
      width: 28px;
      min-height: 28px;
      border-color: transparent;
      background: transparent;
      color: var(--muted);
      font-size: 16px;
    }

    .chip-row {
      display: flex;
      gap: 6px;
      margin-top: 7px;
      overflow-x: auto;
      padding-bottom: 1px;
      scrollbar-width: none;
    }

    .chip-row::-webkit-scrollbar,
    .slot-events::-webkit-scrollbar {
      display: none;
    }

    .chip {
      min-height: 28px;
      padding: 0 9px;
      color: #222222;
      background: #ffffff;
      font-size: 12px;
    }

    .chip.active {
      border-color: var(--accent);
      background: var(--accent);
      color: #ffffff;
    }

    .count-strip {
      display: none;
    }

    .layout {
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 10px;
      align-items: start;
      margin-top: 10px;
      min-width: 0;
    }

    .layout.route-open {
      grid-template-columns: minmax(0, 1fr) minmax(240px, 280px);
    }

    .timeline {
      min-width: 0;
      width: 100%;
      max-width: 100%;
    }

    .matrix-scroll {
      width: 100%;
      max-width: 100%;
      max-height: calc(100vh - 170px);
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: var(--radius);
      background: #ffffff;
    }

    .matrix {
      display: grid;
      grid-template-columns: var(--time-width) var(--body-width);
      grid-template-rows: 52px var(--body-height);
      width: calc(var(--time-width) + var(--body-width));
      min-width: calc(var(--time-width) + var(--body-width));
      position: relative;
    }

    .matrix-corner {
      position: sticky;
      top: 0;
      left: 0;
      z-index: 12;
      display: flex;
      align-items: center;
      justify-content: center;
      border-right: 1px solid var(--line);
      border-bottom: 1px solid var(--line);
      background: #ffffff;
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
    }

    .track-header-row {
      position: sticky;
      top: 0;
      z-index: 10;
      display: grid;
      grid-column: 2;
      grid-row: 1;
      background: #ffffff;
    }

    .track-head {
      min-width: 0;
      padding: 8px 9px;
      border-right: 1px solid var(--line);
      border-bottom: 1px solid var(--line);
      background: #ffffff;
      color: #000000;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 12px;
      font-weight: 700;
      line-height: 1.25;
      overflow: hidden;
    }

    .time-axis {
      position: sticky;
      left: 0;
      z-index: 8;
      grid-column: 1;
      grid-row: 2;
      height: var(--body-height);
      border-right: 1px solid var(--line);
      background: #ffffff;
    }

    .time-tick {
      position: absolute;
      right: 8px;
      color: #8d96a3;
      font-size: 12px;
      transform: translateY(-50%);
      white-space: nowrap;
    }

    .time-tick.is-half-hour {
      color: #a6aeb9;
      font-size: 10px;
      font-weight: 600;
    }

    .matrix-body {
      position: relative;
      grid-column: 2;
      grid-row: 2;
      width: var(--body-width);
      height: var(--body-height);
      background-image:
        linear-gradient(to right, transparent calc(var(--track-width) - 1px), var(--line) calc(var(--track-width) - 1px));
      background-size: var(--track-width) 100%;
    }

    .time-grid-line {
      position: absolute;
      left: 0;
      right: 0;
      height: 1px;
      background: var(--line);
      pointer-events: none;
      z-index: 1;
    }

    .now-line {
      position: absolute;
      left: 0;
      right: 0;
      height: 1px;
      background: #ff3b30;
      z-index: 5;
      pointer-events: none;
    }

    .now-line::after {
      content: "";
      position: absolute;
      top: -5px;
      left: 50%;
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: #ff3b30;
      transform: translateX(-50%);
    }

    .session-block {
      position: absolute;
      z-index: 3;
      display: flex;
      flex-direction: column;
      gap: 2px;
      padding: 5px 6px;
      border: 1px solid rgba(40, 87, 255, 0.2);
      border-left: 3px solid #9ab5ff;
      border-radius: 5px;
      background: #eef3ff;
      color: var(--brand);
      overflow: hidden;
      cursor: pointer;
    }

    .session-block:hover {
      border-color: rgba(40, 87, 255, 0.45);
      box-shadow: 0 4px 14px rgba(40, 87, 255, 0.12);
    }

    .session-block.is-favorite {
      border-color: var(--accent);
      border-left-color: var(--accent);
      background: #fff0f4;
    }

    .session-block.has-conflict {
      background: var(--danger-bg);
      border-color: rgba(194, 65, 12, 0.38);
      border-left-color: var(--danger);
    }

    .session-block.is-compact {
      padding: 3px 5px;
    }

    .session-block.is-compact .block-title {
      -webkit-line-clamp: 1;
    }

    .session-block.is-compact .block-speaker {
      display: none;
    }

    .block-time {
      flex: 0 0 auto;
      color: #2857ff;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 9px;
      font-weight: 700;
      line-height: 1.1;
    }

    .block-title {
      flex: 0 0 auto;
      color: var(--brand);
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 11px;
      font-weight: 700;
      line-height: 1.22;
      display: -webkit-box;
      -webkit-line-clamp: 4;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }

    .block-speaker {
      flex: 0 0 auto;
      color: #5e6a7a;
      font-size: 9px;
      font-weight: 600;
      line-height: 1.28;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      white-space: normal;
      overflow-wrap: anywhere;
      overflow: hidden;
    }

    .detail-backdrop {
      position: fixed;
      inset: 0;
      z-index: 60;
      display: none;
      align-items: center;
      justify-content: center;
      padding: 18px;
      background: rgba(0, 0, 0, 0.32);
    }

    .detail-backdrop.open {
      display: flex;
    }

    .detail-panel {
      width: min(560px, 100%);
      max-height: min(680px, calc(100vh - 36px));
      overflow: auto;
      border-radius: var(--radius);
      background: #ffffff;
      box-shadow: 0 18px 60px rgba(0, 0, 0, 0.18);
    }

    .detail-header {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      padding: 14px;
      border-bottom: 1px solid var(--line);
    }

    .detail-title {
      margin: 4px 0 0;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 18px;
      line-height: 1.35;
    }

    .detail-meta {
      color: var(--muted);
      font-size: 12px;
      line-height: 1.5;
    }

    .detail-close {
      min-width: 32px;
      min-height: 32px;
      padding: 0;
      font-size: 18px;
    }

    .detail-body {
      padding: 14px;
    }

    .detail-speakers {
      margin: 10px 0 0;
      padding-left: 18px;
      color: var(--muted);
      font-size: 13px;
      line-height: 1.55;
    }

    .detail-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      padding: 0 14px 14px;
    }

    .slot {
      display: grid;
      grid-template-columns: 70px minmax(0, 1fr);
      gap: 8px;
      align-items: start;
      margin-bottom: 9px;
    }

    .slot-time {
      position: sticky;
      top: 103px;
      z-index: 5;
      padding: 7px 6px;
      border-radius: var(--radius);
      background: var(--brand);
      color: #ffffff;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-weight: 800;
      text-align: center;
    }

    .slot-meta {
      display: block;
      margin-top: 2px;
      color: rgba(255, 255, 255, 0.72);
      font-size: 11px;
      font-weight: 600;
    }

    .slot-events {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
      gap: 7px;
    }

    .event-card {
      display: flex;
      flex-direction: column;
      min-height: 118px;
      padding: 8px;
      border: 1px solid var(--line);
      border-radius: var(--radius);
      background: var(--surface);
    }

    .event-card.is-ongoing {
      border-style: dashed;
      background: #f9fbff;
    }

    .event-card.is-favorite {
      border-color: var(--accent);
      box-shadow: 0 0 0 1px rgba(255, 45, 85, 0.18);
    }

    .event-kicker {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      align-items: center;
      margin-bottom: 5px;
      color: var(--muted);
      font-size: 11px;
      line-height: 1.25;
    }

    .track-pill,
    .section-pill,
    .ongoing-pill {
      display: inline-flex;
      align-items: center;
      max-width: 100%;
      min-height: 20px;
      padding: 2px 6px;
      border-radius: 60px;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .track-pill {
      background: #f0f3ff;
      color: var(--brand);
      font-weight: 700;
    }

    .section-pill {
      background: #f8f8f8;
      color: #555555;
    }

    .ongoing-pill {
      background: #fff7ed;
      color: var(--danger);
    }

    .event-title {
      margin: 0;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 14px;
      line-height: 1.32;
      font-weight: 700;
      overflow-wrap: anywhere;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }

    .speaker-list {
      margin: 5px 0 0;
      padding: 0;
      color: var(--muted);
      font-size: 11px;
      line-height: 1.35;
      list-style: none;
    }

    .speaker-list li + li {
      margin-top: 2px;
    }

    .card-actions {
      display: flex;
      gap: 6px;
      align-items: center;
      margin-top: auto;
      padding-top: 7px;
    }

    .favorite-button {
      flex: 1;
      min-height: 30px;
      padding: 0 8px;
      border-color: var(--line);
      background: #ffffff;
      color: #222222;
      font-size: 12px;
      font-weight: 700;
    }

    .favorite-button.active {
      border-color: var(--accent);
      background: var(--accent);
      color: white;
    }

    .live-link {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 30px;
      padding: 0 8px;
      border: 1px solid var(--line);
      border-radius: var(--radius);
      color: var(--brand-2);
      background: #ffffff;
      font-size: 12px;
      font-weight: 700;
    }

    .route-panel {
      position: sticky;
      top: 103px;
      border: 1px solid var(--line);
      border-radius: var(--radius);
      background: var(--surface);
      box-shadow: var(--shadow);
      overflow: hidden;
    }

    .route-panel.mobile-collapsed {
      display: none;
    }

    .route-header {
      display: flex;
      gap: 10px;
      align-items: center;
      justify-content: space-between;
      padding: 9px;
      border-bottom: 1px solid var(--line);
      background: #ffffff;
    }

    .route-header h2 {
      margin: 0;
      font-family: Poppins, "Work Sans", Helvetica, Arial, sans-serif;
      font-size: 15px;
      line-height: 1.2;
    }

    .route-actions {
      display: flex;
      gap: 6px;
    }

    .route-actions button {
      min-height: 30px;
      padding: 0 8px;
      font-size: 12px;
    }

    .route-body {
      max-height: calc(100vh - 150px);
      overflow: auto;
      padding: 8px;
    }

    .empty-state,
    .no-results {
      padding: 10px;
      border: 1px dashed #b9c4d4;
      border-radius: var(--radius);
      background: #ffffff;
      color: var(--muted);
      line-height: 1.5;
    }

    .route-day {
      margin: 0 0 6px;
      color: var(--brand);
      font-size: 12px;
      font-weight: 800;
    }

    .route-item {
      padding: 8px 0 9px;
      border-top: 1px solid var(--line);
    }

    .route-item:first-of-type {
      border-top: 0;
    }

    .route-item.conflict {
      margin: 6px -5px 0;
      padding: 7px 5px 8px;
      border: 1px solid rgba(194, 65, 12, 0.28);
      border-radius: var(--radius);
      background: var(--danger-bg);
    }

    .route-time {
      color: var(--brand-2);
      font-size: 12px;
      font-weight: 800;
    }

    .route-title {
      margin: 4px 0 4px;
      font-weight: 740;
      line-height: 1.45;
    }

    .route-track {
      color: var(--muted);
      font-size: 11px;
      line-height: 1.4;
    }

    .route-remove {
      min-height: 28px;
      margin-top: 6px;
      padding: 0 8px;
      color: var(--muted);
      font-size: 11px;
    }

    .conflict-note {
      margin-top: 7px;
      color: var(--danger);
      font-size: 12px;
      line-height: 1.45;
    }

    .toast {
      position: fixed;
      left: 50%;
      bottom: 18px;
      z-index: 50;
      max-width: min(420px, calc(100% - 28px));
      padding: 10px 13px;
      border-radius: var(--radius);
      background: rgba(17, 24, 39, 0.94);
      color: white;
      font-size: 13px;
      line-height: 1.45;
      transform: translate(-50%, 16px);
      opacity: 0;
      pointer-events: none;
      transition: opacity 160ms ease, transform 160ms ease;
    }

    .toast.show {
      transform: translate(-50%, 0);
      opacity: 1;
    }

    .footer {
      width: min(1360px, calc(100% - 24px));
      margin: 0 auto 18px;
      color: var(--muted);
      font-size: 11px;
      line-height: 1.7;
    }

    .mobile-route-toggle {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 104px;
      padding: 0 10px;
      border-color: var(--brand);
      background: var(--brand);
      color: #ffffff;
      font-size: 12px;
      font-weight: 700;
    }

    .mobile-route-toggle:hover,
    .mobile-route-toggle:focus-visible {
      border-color: var(--brand);
      background: var(--brand);
      color: #ffffff;
    }

    .mobile-route-toggle:active {
      border-color: var(--brand);
      background: var(--brand);
      color: #ffffff;
      transform: translateY(1px);
    }

    @media (max-width: 880px) {
      .app {
        width: calc(100% - 12px);
        margin-top: 6px;
      }

      .controls {
        top: 86px;
        padding: 6px;
        border-radius: 0 0 var(--radius) var(--radius);
      }

      .control-grid {
        grid-template-columns: minmax(0, 1fr) auto;
        gap: 6px;
      }

      .topbar-inner {
        display: grid;
        grid-template-columns: 1fr;
        gap: 7px;
        width: 100%;
        min-height: 86px;
        padding: 6px;
      }

      .brand-link {
        display: inline-flex;
        justify-content: flex-start;
        min-height: 36px;
        padding: 0 4px;
      }

      .brand-link img {
        display: block;
        width: 76px;
      }

      .brand-copy {
        flex-direction: column;
        justify-content: center;
        align-items: flex-start;
        gap: 1px;
      }

      .event-name {
        display: inline;
        font-size: 13px;
        line-height: 1.1;
      }

      .site-title {
        padding-left: 0;
        border-left: 0;
        color: var(--brand);
        font-size: 12px;
        line-height: 1.1;
      }

      .tabs {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 6px;
      }

      .tab-button {
        width: 100%;
        min-height: 30px;
        padding: 0 6px;
      }

      .mobile-route-toggle {
        min-width: 74px;
        padding: 0 7px;
      }

      .chip-row {
        margin-top: 6px;
      }

      .layout {
        display: flex;
        flex-direction: column;
        gap: 8px;
        margin-top: 8px;
      }

      .layout.route-open {
        display: flex;
      }

      .matrix-scroll {
        max-height: calc(100vh - 188px);
      }

      .matrix {
        grid-template-columns: var(--time-width) var(--body-width);
        min-width: calc(var(--time-width) + var(--body-width));
      }

      .track-head {
        padding: 7px;
      }

      .session-block {
        padding: 4px 5px;
      }

      .route-panel {
        position: relative;
        top: auto;
        width: 100%;
        order: -1;
      }

      .route-panel.mobile-collapsed .route-body {
        display: none;
      }

      .route-body {
        max-height: none;
      }

      .slot {
        display: block;
        margin-bottom: 8px;
      }

      .slot-time {
        position: relative;
        top: auto;
        display: flex;
        align-items: center;
        justify-content: space-between;
        width: 100%;
        min-height: 32px;
        margin-bottom: 5px;
        padding: 5px 8px;
        text-align: left;
      }

      .slot-meta {
        margin: 0;
      }

      .slot-events {
        display: grid;
        grid-template-columns: 1fr;
        gap: 5px;
        overflow: visible;
        padding-bottom: 0;
      }

      .event-card {
        min-height: auto;
      }
    }

    @media (max-width: 520px) {
      body {
        font-size: 13px;
      }

      .event-title {
        font-size: 13px;
      }

      .card-actions {
        flex-direction: row;
        align-items: center;
      }

      .live-link {
        width: auto;
      }
    }
  </style>
</head>
<body>
  <div class="page-shell">
    <header class="topbar">
      <div class="topbar-inner">
        <a class="brand-link" href="https://2026.baai.ac.cn/schedule" target="_blank" rel="noreferrer">
          <img src="https://2023-assets.baai.ac.cn/2026assets-ac/assets/images/baai-black.png" alt="">
          <span class="brand-copy">
            <span class="event-name">2026 北京智源大会</span>
            <span class="site-title">日程选择时间线</span>
          </span>
        </a>
        <div class="tabs" id="dayTabs"></div>
      </div>
    </header>

    <main class="app">
      <section class="controls" aria-label="日程筛选">
        <div class="control-grid">
          <label class="search-wrap" aria-label="搜索日程">
            <input class="search-input" id="searchInput" type="search" placeholder="搜索标题、讲者、机构、论坛">
            <button class="clear-search" id="clearSearch" type="button" aria-label="清空搜索">×</button>
          </label>
          <button class="mobile-route-toggle" id="mobileRouteToggle" type="button">路线</button>
        </div>
        <div class="chip-row" id="quickChips" aria-label="快速关键词"></div>
        <div class="count-strip" id="countStrip"></div>
      </section>

      <div class="layout">
        <section class="timeline" id="timeline" aria-live="polite"></section>
        <aside class="route-panel mobile-collapsed" id="routePanel" aria-label="我的路线">
          <div class="route-header">
            <h2>我的路线</h2>
            <div class="route-actions">
              <button type="button" id="copyRoute">复制</button>
              <button type="button" id="clearRoute">清空</button>
            </div>
          </div>
          <div class="route-body" id="routeBody"></div>
        </aside>
      </div>
    </main>

    <footer class="footer">
      数据来源：<a href="https://2026.baai.ac.cn/schedule" target="_blank" rel="noreferrer">2026 北京智源大会官方日程</a>。本页为静态快照，时间按 UTC+8 处理。
    </footer>
  </div>
  <div class="toast" id="toast" role="status" aria-live="polite"></div>
  <div class="detail-backdrop" id="detailBackdrop" aria-hidden="true">
    <section class="detail-panel" role="dialog" aria-modal="true" aria-labelledby="detailTitle">
      <div class="detail-header">
        <div>
          <div class="detail-meta" id="detailMeta"></div>
          <h2 class="detail-title" id="detailTitle"></h2>
        </div>
        <button class="detail-close" id="detailClose" type="button" aria-label="关闭详情">×</button>
      </div>
      <div class="detail-body" id="detailBody"></div>
      <div class="detail-actions" id="detailActions"></div>
    </section>
  </div>

  <script>
    const DATA = __SCHEDULE_DATA__;
    const STORAGE_KEY = "baai-2026-favorite-events";
    const QUICK_CHIPS = ["OpenClaw", "Agent", "多模态", "具身", "智算", "安全", "医疗", "教育", "强化学习"];

    const state = {
      selectedDay: "2026-06-12",
      query: "",
      favorites: new Set(JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]")),
      routeCollapsed: true
    };

    const $ = (selector) => document.querySelector(selector);
    const dayTabs = $("#dayTabs");
    const searchInput = $("#searchInput");
    const clearSearch = $("#clearSearch");
    const quickChips = $("#quickChips");
    const countStrip = $("#countStrip");
    const timeline = $("#timeline");
    const routeBody = $("#routeBody");
    const routePanel = $("#routePanel");
    const mobileRouteToggle = $("#mobileRouteToggle");
    const toast = $("#toast");
    const detailBackdrop = $("#detailBackdrop");
    const detailMeta = $("#detailMeta");
    const detailTitle = $("#detailTitle");
    const detailBody = $("#detailBody");
    const detailActions = $("#detailActions");
    const detailClose = $("#detailClose");

    const days = Array.from(
      new Map(DATA.tracks.map((track) => [track.date, track.dayLabel])).entries()
    );
    const events = DATA.events.filter((event) => event.selectable);

    function escapeHtml(value) {
      return String(value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
    }

    function toMin(value) {
      const [hour, minute] = value.split(":").map(Number);
      return hour * 60 + minute;
    }

    function minToTime(minuteValue) {
      const hour = String(Math.floor(minuteValue / 60)).padStart(2, "0");
      const minute = String(minuteValue % 60).padStart(2, "0");
      return `${hour}:${minute}`;
    }

    function overlaps(a, b) {
      return a.date === b.date && toMin(a.start) < toMin(b.end) && toMin(b.start) < toMin(a.end);
    }

    function eventById(id) {
      return events.find((event) => event.id === id);
    }

    function saveFavorites() {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(Array.from(state.favorites)));
    }

    function showToast(message) {
      toast.textContent = message;
      toast.classList.add("show");
      window.clearTimeout(showToast.timer);
      showToast.timer = window.setTimeout(() => toast.classList.remove("show"), 1800);
    }

    function getVisibleEvents() {
      const query = state.query.trim().toLowerCase();
      return events
        .filter((event) => event.date === state.selectedDay)
        .filter((event) => !query || event.searchText.includes(query))
        .sort((a, b) => toMin(a.start) - toMin(b.start) || toMin(a.end) - toMin(b.end) || a.track.localeCompare(b.track, "zh-Hans-CN"));
    }

    function renderTabs() {
      dayTabs.innerHTML = days.map(([date, label]) => {
        return `<button type="button" class="tab-button ${date === state.selectedDay ? "active" : ""}" data-day="${date}">${escapeHtml(label)}</button>`;
      }).join("");
    }

    function renderChips() {
      quickChips.innerHTML = QUICK_CHIPS.map((chip) => {
        const active = state.query === chip;
        return `<button type="button" class="chip ${active ? "active" : ""}" data-chip="${escapeHtml(chip)}">${escapeHtml(chip)}</button>`;
      }).join("");
    }

    function renderCounts(visible) {
      const trackCount = new Set(visible.map((event) => event.track)).size;
      const slotCount = new Set(visible.map((event) => event.start)).size;
      countStrip.innerHTML = `
        <span>${visible.length} 匹配</span>
        <span>${trackCount} 论坛</span>
        <span>${slotCount} 时间</span>
        <span>已收藏 ${state.favorites.size} 个</span>
      `;
    }

    function renderTimeline() {
      const visible = getVisibleEvents();
      renderTabs();
      renderChips();
      renderCounts(visible);
      searchInput.value = state.query;

      if (!visible.length) {
        timeline.innerHTML = `<div class="no-results">无匹配结果</div>`;
        return;
      }

      const tracks = DATA.tracks
        .filter((track) => track.date === state.selectedDay)
        .filter((track) => visible.some((event) => event.trackId === track.id))
        .sort((a, b) => {
          const firstA = Math.min(...visible.filter((event) => event.trackId === a.id).map((event) => toMin(event.start)));
          const firstB = Math.min(...visible.filter((event) => event.trackId === b.id).map((event) => toMin(event.start)));
          return firstA - firstB || a.title.localeCompare(b.title, "zh-Hans-CN");
        });
      const trackIndex = new Map(tracks.map((track, index) => [track.id, index]));
      const startMin = Math.floor(Math.min(...visible.map((event) => toMin(event.start))) / 30) * 30;
      const endMin = Math.ceil(Math.max(...visible.map((event) => toMin(event.end))) / 30) * 30;
      const isMobile = window.matchMedia("(max-width: 880px)").matches;
      const trackWidth = window.matchMedia("(max-width: 880px)").matches ? 168 : 188;
      const timeWidth = window.matchMedia("(max-width: 880px)").matches ? 54 : 64;
      const bodyWidth = tracks.length * trackWidth;
      const layout = buildTimeLayout(visible, trackIndex, startMin, endMin, isMobile, trackWidth);
      const bodyHeight = Math.max(420, layout.bodyHeight);
      const ticks = [];
      const gridLines = [];
      for (const segment of layout.segments) {
        const halfHourClass = segment.start % 60 === 30 ? " is-half-hour" : "";
        ticks.push(`<div class="time-tick${halfHourClass}" style="top:${segment.offset}px">${minToTime(segment.start)}</div>`);
        gridLines.push(`<div class="time-grid-line" style="top:${segment.offset}px"></div>`);
      }
      gridLines.push(`<div class="time-grid-line" style="top:${layout.timeToY(endMin)}px"></div>`);
      const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Hong_Kong" });
      const now = new Date();
      const nowInUtc8 = Number(new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Hong_Kong", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(now).find((part) => part.type === "hour").value) * 60
        + Number(new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Hong_Kong", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(now).find((part) => part.type === "minute").value);
      const showNow = state.selectedDay === today && nowInUtc8 >= startMin && nowInUtc8 <= endMin;
      timeline.innerHTML = `
        <div class="matrix-scroll" aria-label="日程矩阵">
          <div class="matrix" style="--track-count:${tracks.length};--track-width:${trackWidth}px;--time-width:${timeWidth}px;--body-width:${bodyWidth}px;--body-height:${bodyHeight}px">
            <div class="matrix-corner">时间</div>
            <div class="track-header-row" style="grid-template-columns:repeat(${tracks.length}, ${trackWidth}px)">
              ${tracks.map((track) => `<div class="track-head" title="${escapeHtml(track.title)}">${escapeHtml(track.title)}</div>`).join("")}
            </div>
            <div class="time-axis">${ticks.join("")}</div>
            <div class="matrix-body">
              ${gridLines.join("")}
              ${showNow ? `<div class="now-line" style="top:${layout.timeToY(nowInUtc8)}px"></div>` : ""}
              ${layout.placements.map((placement) => renderMatrixBlock(placement, trackWidth)).join("")}
            </div>
          </div>
        </div>
      `;
    }

    function visualLength(value) {
      return Array.from(String(value || "")).reduce((total, char) => total + (/[\u0000-\u00ff]/.test(char) ? 0.55 : 1), 0);
    }

    function estimatedBlockHeight(event, isMobile, trackWidth) {
      const innerWidth = Math.max(90, trackWidth - 22);
      const charsPerLine = Math.max(9, Math.floor(innerWidth / (isMobile ? 12 : 10.5)));
      const titleLines = Math.min(4, Math.max(1, Math.ceil(visualLength(event.title) / charsPerLine)));
      const speaker = event.speakers[0] || "";
      const speakerLines = speaker
        ? Math.min(2, Math.max(1, Math.ceil(visualLength(speaker) / charsPerLine)))
        : 0;
      const titleLineHeight = isMobile ? 18 : 14;
      const speakerLineHeight = isMobile ? 16 : 11;
      const timeLineHeight = isMobile ? 14 : 10;
      const verticalPadding = isMobile ? 14 : 14;
      const gap = speaker ? 3 : 0;
      const safetyBuffer = speaker ? 14 : 8;
      return Math.ceil(verticalPadding + timeLineHeight + titleLines * titleLineHeight + speakerLines * speakerLineHeight + gap + safetyBuffer);
    }

    function buildTimeLayout(visible, trackIndex, startMin, endMin, isMobile, trackWidth) {
      const defaultSegmentHeight = isMobile ? 104 : 90;
      const basePxPerMinute = defaultSegmentHeight / 30;
      const minBlockHeight = 24;
      const blockGap = 4;
      const segmentPadding = 6;
      const segmentStarts = [];
      for (let minute = startMin; minute < endMin; minute += 30) {
        segmentStarts.push(minute);
      }
      const segments = segmentStarts.map((minute) => ({ start: minute, height: defaultSegmentHeight, offset: 0 }));
      const segmentByStart = new Map(segments.map((segment) => [segment.start, segment]));
      const groups = new Map();
      for (const event of visible) {
        const bucket = Math.floor(toMin(event.start) / 30) * 30;
        const key = `${bucket}|${event.trackId}`;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(event);
      }
      for (const [key, items] of groups.entries()) {
        const [bucketText] = key.split("|");
        const bucket = Number(bucketText);
        const segment = segmentByStart.get(bucket);
        if (!segment) continue;
        let bottom = segmentPadding;
        const sorted = [...items].sort((a, b) => toMin(a.start) - toMin(b.start) || toMin(a.end) - toMin(b.end));
        for (const event of sorted) {
          const desiredTop = segmentPadding + ((toMin(event.start) - bucket) / 30) * defaultSegmentHeight;
          const top = Math.max(desiredTop, bottom ? bottom + blockGap : desiredTop);
          const estimatedHeight = Math.max(minBlockHeight, estimatedBlockHeight(event, isMobile, trackWidth));
          const durationInSegment = Math.max(
            1,
            Math.min(toMin(event.end), bucket + 30) - Math.max(toMin(event.start), bucket)
          );
          const visualFraction = Math.max(durationInSegment / 30, 0.5);
          segment.height = Math.max(segment.height, Math.ceil((estimatedHeight + segmentPadding * 2) / visualFraction));
          bottom = top + estimatedHeight;
        }
        segment.height = Math.max(segment.height, Math.ceil(bottom + segmentPadding));
      }

      function refreshOffsets() {
        let offset = 0;
        for (const segment of segments) {
          segment.offset = offset;
          offset += segment.height;
        }
        return offset;
      }

      let baseBodyHeight = refreshOffsets();

      function timeToY(minute) {
        if (minute <= startMin) return 0;
        if (minute >= endMin) return baseBodyHeight;
        const bucket = Math.floor(minute / 30) * 30;
        const segment = segmentByStart.get(bucket) || segments[segments.length - 1];
        return Math.round(segment.offset + ((minute - segment.start) / 30) * segment.height);
      }

      const byTrack = new Map();
      for (const event of visible) {
        if (!byTrack.has(event.trackId)) byTrack.set(event.trackId, []);
        byTrack.get(event.trackId).push(event);
      }

      const placements = [];
      for (const [trackId, items] of byTrack.entries()) {
        let previousBottom = -Infinity;
        const sorted = [...items].sort((a, b) => {
          const startDelta = toMin(a.start) - toMin(b.start);
          if (startDelta) return startDelta;
          const durationA = toMin(a.end) - toMin(a.start);
          const durationB = toMin(b.end) - toMin(b.start);
          return durationA - durationB || a.title.localeCompare(b.title, "zh-Hans-CN");
        });
        for (const event of sorted) {
          const desiredTop = timeToY(toMin(event.start)) + 3;
          const temporalHeight = Math.max(18, timeToY(toMin(event.end)) - timeToY(toMin(event.start)) - 6);
          const naturalHeight = Math.max(minBlockHeight, temporalHeight);
          const top = Math.max(desiredTop, previousBottom + blockGap);
          const bottom = top + naturalHeight;
          previousBottom = bottom;
          placements.push({
            event,
            columnIndex: trackIndex.get(trackId),
            top: Math.round(top),
            height: Math.round(naturalHeight)
          });
        }
      }

      const maxBottom = placements.length
        ? Math.max(...placements.map((placement) => placement.top + placement.height + segmentPadding))
        : baseBodyHeight;
      return {
        segments,
        placements: placements.sort((a, b) => a.top - b.top || a.columnIndex - b.columnIndex),
        bodyHeight: Math.ceil(Math.max(baseBodyHeight, maxBottom)),
        timeToY
      };
    }

    function renderMatrixBlock(placement, trackWidth) {
      const event = placement.event;
      const isFavorite = state.favorites.has(event.id);
      const allFavorites = favoriteEvents();
      const hasConflict = isFavorite && conflictsFor(event, allFavorites).length > 0;
      const left = placement.columnIndex * trackWidth + 5;
      const top = placement.top;
      const height = placement.height;
      const isCompact = height < 36;
      const speaker = event.speakers[0] || "";
      const title = escapeHtml(event.title);
      const timeText = `${event.start}-${event.end}`;
      const tooltip = escapeHtml([timeText, event.title, speaker].filter(Boolean).join(" · "));
      return `
        <article class="session-block ${isCompact ? "is-compact" : ""} ${isFavorite ? "is-favorite" : ""} ${hasConflict ? "has-conflict" : ""}" data-event-id="${event.id}" data-detail="${event.id}" style="left:${left}px;top:${top}px;width:${trackWidth - 10}px;height:${height}px" title="${tooltip}">
          <div class="block-time">${escapeHtml(timeText)}</div>
          <div class="block-title">${title}</div>
          ${speaker ? `<div class="block-speaker">${escapeHtml(speaker)}</div>` : ""}
        </article>
      `;
    }

    function favoriteEvents() {
      return Array.from(state.favorites)
        .map(eventById)
        .filter(Boolean)
        .sort((a, b) => a.date.localeCompare(b.date) || toMin(a.start) - toMin(b.start) || a.track.localeCompare(b.track, "zh-Hans-CN"));
    }

    function conflictsFor(target, allFavorites) {
      return allFavorites.filter((event) => event.id !== target.id && overlaps(target, event));
    }

    function renderRoute() {
      const items = favoriteEvents();
      mobileRouteToggle.textContent = state.routeCollapsed
        ? `路线（${items.length}）`
        : `收起（${items.length}）`;
      routePanel.classList.toggle("mobile-collapsed", state.routeCollapsed);
      document.querySelector(".layout").classList.toggle("route-open", !state.routeCollapsed);

      if (!items.length) {
        routeBody.innerHTML = `<div class="empty-state">未收藏</div>`;
        return;
      }

      const groups = new Map();
      for (const item of items) {
        const label = item.dayLabel;
        if (!groups.has(label)) groups.set(label, []);
        groups.get(label).push(item);
      }

      routeBody.innerHTML = Array.from(groups.entries()).map(([label, groupItems]) => `
        <div class="route-day">${escapeHtml(label)}</div>
        ${groupItems.map((event) => {
          const conflicts = conflictsFor(event, items);
          return `
            <div class="route-item ${conflicts.length ? "conflict" : ""}">
              <div class="route-time">${event.start}-${event.end}</div>
              <div class="route-title">${escapeHtml(event.title)}</div>
              <div class="route-track">${escapeHtml(event.track)}</div>
              ${conflicts.length ? `<div class="conflict-note">与 ${conflicts.map((item) => escapeHtml(item.title)).join(" / ")} 时间重叠</div>` : ""}
              <button type="button" class="route-remove" data-remove="${event.id}">取消收藏</button>
            </div>
          `;
        }).join("")}
      `).join("");
    }

    function toggleFavorite(id) {
      const event = eventById(id);
      if (!event) return;
      if (state.favorites.has(id)) {
        state.favorites.delete(id);
        showToast("已从路线移除");
      } else {
        state.favorites.add(id);
        const conflicts = conflictsFor(event, favoriteEvents());
        showToast(conflicts.length ? "已收藏，但和现有路线有时间冲突" : "已收藏到路线");
      }
      saveFavorites();
      renderTimeline();
      renderRoute();
    }

    function showDetail(id) {
      const event = eventById(id);
      if (!event) return;
      const isFavorite = state.favorites.has(event.id);
      detailMeta.textContent = `${event.dayLabel} ${event.start}-${event.end} · ${event.track}`;
      detailTitle.textContent = event.title;
      detailBody.innerHTML = `
        ${event.section ? `<div class="detail-meta">${escapeHtml(event.section)}</div>` : ""}
        ${event.speakers.length ? `<ul class="detail-speakers">${event.speakers.map((speaker) => `<li>${escapeHtml(speaker)}</li>`).join("")}</ul>` : `<div class="detail-meta">暂无讲者信息</div>`}
      `;
      detailActions.innerHTML = `
        <button type="button" class="favorite-button ${isFavorite ? "active" : ""}" data-favorite="${event.id}">${isFavorite ? "取消收藏" : "收藏到路线"}</button>
        ${event.liveUrl ? `<a class="live-link" href="${escapeHtml(event.liveUrl)}" target="_blank" rel="noreferrer">直播</a>` : ""}
      `;
      detailBackdrop.classList.add("open");
      detailBackdrop.setAttribute("aria-hidden", "false");
      detailClose.focus();
    }

    function closeDetail() {
      detailBackdrop.classList.remove("open");
      detailBackdrop.setAttribute("aria-hidden", "true");
    }

    function routeText() {
      const items = favoriteEvents();
      if (!items.length) return "我的智源大会路线为空";
      return items.map((event) => {
        const speaker = event.speakers[0] ? `｜${event.speakers[0]}` : "";
        return `${event.dayLabel} ${event.start}-${event.end}｜${event.track}｜${event.title}${speaker}`;
      }).join("\n");
    }

    async function copyRoute() {
      const text = routeText();
      try {
        await navigator.clipboard.writeText(text);
        showToast("路线已复制");
      } catch {
        const area = document.createElement("textarea");
        area.value = text;
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
        showToast("路线已复制");
      }
    }

    function wireEvents() {
      dayTabs.addEventListener("click", (event) => {
        const button = event.target.closest("[data-day]");
        if (!button) return;
        state.selectedDay = button.dataset.day;
        renderTimeline();
      });

      searchInput.addEventListener("input", () => {
        state.query = searchInput.value.trim();
        renderTimeline();
      });

      clearSearch.addEventListener("click", () => {
        state.query = "";
        renderTimeline();
        searchInput.focus();
      });

      quickChips.addEventListener("click", (event) => {
        const button = event.target.closest("[data-chip]");
        if (!button) return;
        state.query = state.query === button.dataset.chip ? "" : button.dataset.chip;
        renderTimeline();
      });

      timeline.addEventListener("click", (event) => {
        const live = event.target.closest("[data-live]");
        if (live) return;
        const favorite = event.target.closest("[data-favorite]");
        if (favorite) {
          event.stopPropagation();
          toggleFavorite(favorite.dataset.favorite);
          return;
        }
        const detail = event.target.closest("[data-detail]");
        if (!detail) return;
        showDetail(detail.dataset.detail);
      });

      routeBody.addEventListener("click", (event) => {
        const button = event.target.closest("[data-remove]");
        if (!button) return;
        toggleFavorite(button.dataset.remove);
      });

      detailActions.addEventListener("click", (event) => {
        const favorite = event.target.closest("[data-favorite]");
        if (!favorite) return;
        toggleFavorite(favorite.dataset.favorite);
        showDetail(favorite.dataset.favorite);
      });

      detailClose.addEventListener("click", closeDetail);

      detailBackdrop.addEventListener("click", (event) => {
        if (event.target === detailBackdrop) closeDetail();
      });

      document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") closeDetail();
      });

      $("#clearRoute").addEventListener("click", () => {
        state.favorites.clear();
        saveFavorites();
        renderTimeline();
        renderRoute();
        showToast("路线已清空");
      });

      $("#copyRoute").addEventListener("click", copyRoute);

      mobileRouteToggle.addEventListener("click", () => {
        state.routeCollapsed = !state.routeCollapsed;
        renderRoute();
      });
    }

    renderTimeline();
    renderRoute();
    wireEvents();
  </script>
</body>
</html>
'''
    return template.replace("__SCHEDULE_DATA__", payload)


def main() -> int:
    html = fetch_schedule_html()
    data = parse_schedule(html)
    rendered = render_html(data)
    OUT_PATH.write_text(rendered, encoding="utf-8")

    live_count = len({track["liveUrl"] for track in data["tracks"] if track["liveUrl"]})
    selectable_count = sum(1 for event in data["events"] if event["selectable"])
    group_count = sum(1 for event in data["events"] if event["isGroup"])
    print(f"Wrote {OUT_PATH}")
    print(f"Tracks: {len(data['tracks'])}; live links: {live_count}")
    print(f"Events: {len(data['events'])}; selectable: {selectable_count}; groups: {group_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
