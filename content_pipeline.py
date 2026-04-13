#!/usr/bin/env python3
"""
Content Pipeline — BĐS Personal Brand (Vinhomes Ocean Park)
============================================================
Thu thập tín hiệu thị trường mỗi ngày để tạo nội dung cho Facebook & TikTok.
Focus: Vinhomes Ocean Park (OCP 1/2/3) + Góc nhìn tài chính vĩ mô.

Chạy tự động:
    python content_pipeline.py

Cài đặt cron (mỗi ngày lúc 7:00 sáng):
    0 7 * * * /usr/bin/python3 /path/to/content_pipeline.py >> /path/to/pipeline.log 2>&1

Cần có trong .env:
    YOUTUBE_API_KEY=...
"""

from __future__ import annotations

import email.utils
import json
import logging
import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from googleapiclient.discovery import build
from pytrends.request import TrendReq

load_dotenv()

# ── Configuration ─────────────────────────────────────────────────────────────

YOUTUBE_API_KEY: str = os.getenv("YOUTUBE_API_KEY", "")

RSS_FEEDS: dict[str, str] = {
    "CafeF BĐS":            "https://cafef.vn/bat-dong-san.rss",
    "VnEconomy BĐS":        "https://vneconomy.vn/bat-dong-san.rss",
    "CafeF Tài chính NH":   "https://cafef.vn/tai-chinh-ngan-hang.rss",
    "VnEconomy Tài chính":  "https://vneconomy.vn/tai-chinh.rss",
    "BaoDauTu BĐS":         "https://rss.baodautu.vn/bat-dong-san.rss",
    "TuoiTre Kinh doanh":   "https://tuoitre.vn/rss/kinh-doanh.rss",
    "VietnamBiz":           "https://vietnambiz.vn/rss.htm",
}

TRENDS_KEYWORDS: list[str] = [
    "vinhomes ocean park",
    "vinhomes ocean park 2 3",
    "lai suat ngan hang",
    "quy hoach ha noi",
    "chung cu thap tang",
    "bat dong san ha noi",
    "du an vinhomes",
]

# @handle hoặc channel ID đều được hỗ trợ
YOUTUBE_CHANNELS: list[str] = [
    "@tranminhbds",
    "@LeVanThangOfficial",
    "@TaichinhKinhdoanhTV",
    "@Hoangrealtorvn",
]

OUTPUT_DIR = Path("pipeline_output")

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1a — RSS Feeds  (XML parser thuần — không cần feedparser)
# ─────────────────────────────────────────────────────────────────────────────

_HEADERS = {"User-Agent": "Mozilla/5.0 ContentPipelineBDS/1.0"}


def _parse_date(raw: str | None) -> datetime | None:
    """Chuyển chuỗi ngày RSS/Atom sang datetime UTC. Trả về None nếu lỗi."""
    if not raw:
        return None
    raw = raw.strip()
    # RFC 2822 (RSS 2.0): "Mon, 13 Apr 2026 10:00:00 +0700"
    try:
        return email.utils.parsedate_to_datetime(raw).astimezone(timezone.utc)
    except Exception:
        pass
    # ISO 8601 (Atom): "2026-04-13T10:00:00+07:00"
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        pass
    return None


def _text(el: ET.Element | None) -> str:
    """Lấy text an toàn từ element XML."""
    if el is None:
        return ""
    return (el.text or "").strip()


def _parse_feed_xml(xml_bytes: bytes, source_name: str, cutoff: datetime) -> list[dict[str, Any]]:
    """
    Parse RSS 2.0 hoặc Atom feed từ raw bytes.
    Trả về list các bài mới hơn cutoff.
    """
    root = ET.fromstring(xml_bytes)
    items: list[dict[str, Any]] = []

    # ── Atom feed ────────────────────────────────────────────────────────────
    if "atom" in root.tag.lower() or root.tag == "{http://www.w3.org/2005/Atom}feed":
        ns = "http://www.w3.org/2005/Atom"
        for entry in root.findall(f"{{{ns}}}entry"):
            pub_raw = (
                _text(entry.find(f"{{{ns}}}published"))
                or _text(entry.find(f"{{{ns}}}updated"))
            )
            pub_dt = _parse_date(pub_raw)
            if pub_dt is None or pub_dt < cutoff:
                continue

            link_el = entry.find(f"{{{ns}}}link")
            url = ""
            if link_el is not None:
                url = link_el.get("href") or _text(link_el)

            items.append({
                "source_name":    source_name,
                "title":          _text(entry.find(f"{{{ns}}}title")),
                "url":            url,
                "published_date": pub_dt.isoformat(),
            })

    # ── RSS 2.0 (và RSS 1.0 / RDF) ───────────────────────────────────────────
    else:
        channel = root.find("channel")
        search_root = channel if channel is not None else root

        for item in search_root.findall("item"):
            pub_raw = (
                _text(item.find("pubDate"))
                or _text(item.find("{http://purl.org/dc/elements/1.1/}date"))
            )
            pub_dt = _parse_date(pub_raw)
            if pub_dt is None or pub_dt < cutoff:
                continue

            items.append({
                "source_name":    source_name,
                "title":          _text(item.find("title")),
                "url":            _text(item.find("link")),
                "published_date": pub_dt.isoformat(),
            })

    return items


def fetch_rss_articles() -> list[dict[str, Any]]:
    """
    Lấy bài đăng mới trong 24 giờ qua từ tất cả RSS feeds.
    Dùng xml.etree.ElementTree + requests — không cần feedparser.

    Returns:
        List[dict] với keys: source_name, title, url, published_date
    """
    cutoff   = datetime.now(tz=timezone.utc) - timedelta(hours=24)
    articles: list[dict[str, Any]] = []

    for source_name, url in RSS_FEEDS.items():
        log.info(f"[RSS] Fetching: {source_name}")
        try:
            resp = requests.get(url, headers=_HEADERS, timeout=15)
            resp.raise_for_status()

            new_items = _parse_feed_xml(resp.content, source_name, cutoff)
            articles.extend(new_items)
            log.info(f"  -> {len(new_items)} bai moi trong 24h")

        except requests.RequestException as exc:
            log.error(f"  X HTTP error {source_name}: {exc}")
        except ET.ParseError as exc:
            log.error(f"  X XML parse error {source_name}: {exc}")
        except Exception as exc:
            log.error(f"  X {source_name}: {exc}")

    articles.sort(key=lambda a: a["published_date"], reverse=True)
    log.info(f"[RSS] Tong cong: {len(articles)} bai\n")
    return articles


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1b — Google Trends
# ─────────────────────────────────────────────────────────────────────────────

def _classify_signal(pct_change: float) -> str:
    if pct_change > 20:
        return "Tang manh"
    if pct_change > 5:
        return "Tang nhe"
    return "Binh thuong"


def fetch_google_trends() -> list[dict[str, Any]]:
    """
    Lay Google Trends tai VN, so sanh tuan hien tai vs tuan truoc.
    pytrends gioi han 5 keywords/request -> tu dong chia batch.
    """
    results: list[dict[str, Any]] = []
    try:
        pytrends = TrendReq(hl="vi-VN", tz=420, timeout=(10, 25))  # UTC+7
    except Exception as exc:
        log.error(f"[Trends] Khong khoi tao duoc TrendReq (kiem tra ket noi mang): {exc}")
        return results

    batch_size = 5
    batches = [
        TRENDS_KEYWORDS[i : i + batch_size]
        for i in range(0, len(TRENDS_KEYWORDS), batch_size)
    ]

    for batch in batches:
        log.info(f"[Trends] Keywords: {batch}")
        try:
            pytrends.build_payload(batch, geo="VN", timeframe="now 14-d")
            df = pytrends.interest_over_time()

            if df.empty:
                log.warning("  Khong co du lieu Trends cho batch nay")
                continue

            if "isPartial" in df.columns:
                df = df.drop(columns=["isPartial"])

            mid = len(df) // 2
            df_prev = df.iloc[:mid]
            df_curr = df.iloc[mid:]

            for kw in batch:
                if kw not in df.columns:
                    log.warning(f"  Khong co du lieu cho: {kw}")
                    continue

                prev_avg = float(df_prev[kw].mean())
                curr_avg = float(df_curr[kw].mean())

                if prev_avg == 0:
                    pct_change = 100.0 if curr_avg > 0 else 0.0
                else:
                    pct_change = (curr_avg - prev_avg) / prev_avg * 100

                signal = _classify_signal(pct_change)
                results.append({
                    "keyword":       kw,
                    "prev_week_avg": round(prev_avg, 2),
                    "curr_week_avg": round(curr_avg, 2),
                    "pct_change":    round(pct_change, 2),
                    "signal_score":  signal,
                })
                log.info(f"  {kw!r:40s}  {pct_change:+6.1f}%  -> {signal}")

            time.sleep(2)  # tranh rate-limit

        except Exception as exc:
            log.error(f"  X Google Trends batch {batch}: {exc}")

    log.info(f"[Trends] Tong cong: {len(results)} keywords\n")
    return results


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1c — YouTube Data API v3
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_channel_id(youtube: Any, handle: str) -> str | None:
    """Chuyen doi @handle -> channel ID qua YouTube API."""
    try:
        resp = (
            youtube.channels()
            .list(part="id", forHandle=handle.lstrip("@"))
            .execute()
        )
        items = resp.get("items", [])
        if items:
            return items[0]["id"]
        log.warning(f"  Khong tim thay channel cho: {handle}")
        return None
    except Exception as exc:
        log.warning(f"  Khong resolve duoc {handle}: {exc}")
        return None


def fetch_youtube_videos() -> list[dict[str, Any]]:
    """
    Lay video moi (7 ngay qua) tu cac channel, kem signal_score = views/ngay.
    Sap xep theo views_per_day giam dan.
    """
    if not YOUTUBE_API_KEY:
        log.warning("[YouTube] YOUTUBE_API_KEY chua duoc set -- bo qua buoc nay.\n")
        return []

    youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY)
    now_utc = datetime.now(tz=timezone.utc)
    published_after = (now_utc - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    videos: list[dict[str, Any]] = []

    for handle in YOUTUBE_CHANNELS:
        log.info(f"[YouTube] Channel: {handle}")

        channel_id = _resolve_channel_id(youtube, handle)
        if not channel_id:
            continue

        try:
            search_resp = (
                youtube.search()
                .list(
                    part="id,snippet",
                    channelId=channel_id,
                    publishedAfter=published_after,
                    type="video",
                    maxResults=10,
                    order="date",
                )
                .execute()
            )

            video_ids = [
                item["id"]["videoId"]
                for item in search_resp.get("items", [])
            ]

            if not video_ids:
                log.info("  -> Khong co video moi trong 7 ngay")
                continue

            stats_resp = (
                youtube.videos()
                .list(part="snippet,statistics", id=",".join(video_ids))
                .execute()
            )

            batch_videos: list[dict[str, Any]] = []
            for item in stats_resp.get("items", []):
                snippet = item["snippet"]
                stats   = item.get("statistics", {})

                pub_str    = snippet["publishedAt"]
                pub_dt     = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                days_since = max((now_utc - pub_dt).total_seconds() / 86400, 1)

                view_count = int(stats.get("viewCount", 0))
                like_count = int(stats.get("likeCount", 0))
                vpd        = round(view_count / days_since, 1)

                batch_videos.append({
                    "video_id":      item["id"],
                    "handle":        handle,
                    "channel_title": snippet["channelTitle"],
                    "title":         snippet["title"],
                    "published_at":  pub_str,
                    "view_count":    view_count,
                    "like_count":    like_count,
                    "days_since":    round(days_since, 1),
                    "views_per_day": vpd,
                    "url":           f"https://www.youtube.com/watch?v={item['id']}",
                })

            top_vpd = max((v["views_per_day"] for v in batch_videos), default=0)
            log.info(f"  -> {len(batch_videos)} video | top views/ngay: {top_vpd:,.0f}")
            videos.extend(batch_videos)

            time.sleep(0.5)

        except Exception as exc:
            log.error(f"  X YouTube {handle}: {exc}")

    videos.sort(key=lambda v: v["views_per_day"], reverse=True)
    log.info(f"[YouTube] Tong cong: {len(videos)} video\n")
    return videos


# ─────────────────────────────────────────────────────────────────────────────
# Summary
# ─────────────────────────────────────────────────────────────────────────────

def _print_summary(payload: dict[str, Any]) -> None:
    articles = payload["rss_articles"]
    trends   = payload["google_trends"]
    videos   = payload["youtube_videos"]

    sep = "-" * 60
    log.info(sep)
    log.info("TONG KET")
    log.info(sep)
    log.info(f"RSS    : {len(articles)} bai moi trong 24h")
    if articles:
        log.info(f"  Top : {articles[0]['title'][:70]}")

    log.info(f"Trends : {len(trends)} keywords")
    for t in trends:
        if t["signal_score"] != "Binh thuong":
            log.info(f"  {t['signal_score']:15s}  {t['keyword']}  ({t['pct_change']:+.1f}%)")

    log.info(f"YouTube: {len(videos)} video")
    if videos:
        top = videos[0]
        log.info(f"  Top : {top['title'][:55]}  ({top['views_per_day']:,.0f} views/ngay)")

    log.info(sep)


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main() -> dict[str, Any]:
    log.info("=" * 60)
    log.info("  CONTENT PIPELINE -- BDS PERSONAL BRAND")
    log.info(f"  {datetime.now().strftime('%A, %d/%m/%Y %H:%M:%S')}")
    log.info("=" * 60 + "\n")

    OUTPUT_DIR.mkdir(exist_ok=True)

    payload: dict[str, Any] = {
        "collected_at":   datetime.now(tz=timezone.utc).isoformat(),
        "rss_articles":   fetch_rss_articles(),
        "google_trends":  fetch_google_trends(),
        "youtube_videos": fetch_youtube_videos(),
    }

    date_str = datetime.now().strftime("%Y-%m-%d")
    out_path = OUTPUT_DIR / f"pipeline_{date_str}.json"
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _print_summary(payload)
    log.info(f"Da luu -> {out_path}")

    return payload


if __name__ == "__main__":
    main()
