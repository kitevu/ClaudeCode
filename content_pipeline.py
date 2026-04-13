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

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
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
# STEP 1a — RSS Feeds
# ─────────────────────────────────────────────────────────────────────────────

def fetch_rss_articles() -> list[dict[str, Any]]:
    """
    Lấy bài đăng mới trong 24 giờ qua từ tất cả RSS feeds.

    Returns:
        List[dict] với keys: source_name, title, url, published_date
    """
    cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=24)
    articles: list[dict[str, Any]] = []

    for source_name, url in RSS_FEEDS.items():
        log.info(f"[RSS] Fetching: {source_name}")
        try:
            feed = feedparser.parse(url, agent="Mozilla/5.0 ContentPipelineBDS/1.0")

            if feed.bozo and not feed.entries:
                log.warning(f"  ⚠ Feed lỗi: {feed.bozo_exception}")
                continue

            count_new = 0
            for entry in feed.entries:
                # Thử published_parsed trước, fallback sang updated_parsed
                pub_struct = entry.get("published_parsed") or entry.get("updated_parsed")
                if pub_struct is None:
                    continue

                pub_dt = datetime(*pub_struct[:6], tzinfo=timezone.utc)
                if pub_dt < cutoff:
                    continue  # bài cũ hơn 24h → bỏ qua

                articles.append({
                    "source_name":    source_name,
                    "title":          entry.get("title", "").strip(),
                    "url":            entry.get("link", ""),
                    "published_date": pub_dt.isoformat(),
                })
                count_new += 1

            log.info(f"  → {count_new} bài mới trong 24h")

        except Exception as exc:
            log.error(f"  ✗ {source_name}: {exc}")

    # Sắp xếp mới nhất lên trên
    articles.sort(key=lambda a: a["published_date"], reverse=True)
    log.info(f"[RSS] Tổng cộng: {len(articles)} bài\n")
    return articles


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1b — Google Trends
# ─────────────────────────────────────────────────────────────────────────────

def _classify_signal(pct_change: float) -> str:
    """Phân loại tín hiệu dựa trên % thay đổi interest."""
    if pct_change > 20:
        return "Tăng mạnh"
    if pct_change > 5:
        return "Tăng nhẹ"
    return "Bình thường"


def fetch_google_trends() -> list[dict[str, Any]]:
    """
    Lấy Google Trends tại VN, so sánh tuần hiện tại vs tuần trước.

    pytrends giới hạn 5 keywords/request → tự động chia batch.

    Returns:
        List[dict] với keys: keyword, prev_week_avg, curr_week_avg,
                              pct_change, signal_score
    """
    results: list[dict[str, Any]] = []
    pytrends = TrendReq(hl="vi-VN", tz=420, timeout=(10, 25))  # UTC+7

    # Chia keywords thành batch ≤5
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
                log.warning("  ⚠ Không có dữ liệu Trends cho batch này")
                continue

            # Loại cột 'isPartial' nếu có
            if "isPartial" in df.columns:
                df = df.drop(columns=["isPartial"])

            # Chia đôi: nửa đầu = tuần trước, nửa sau = tuần hiện tại
            mid = len(df) // 2
            df_prev = df.iloc[:mid]
            df_curr = df.iloc[mid:]

            for kw in batch:
                if kw not in df.columns:
                    log.warning(f"  ⚠ Không có dữ liệu cho: {kw}")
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
                log.info(f"  {kw!r:40s}  {pct_change:+6.1f}%  → {signal}")

            # Tránh rate-limit của Google
            time.sleep(2)

        except Exception as exc:
            log.error(f"  ✗ Google Trends batch {batch}: {exc}")

    log.info(f"[Trends] Tổng cộng: {len(results)} keywords\n")
    return results


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1c — YouTube Data API v3
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_channel_id(youtube: Any, handle: str) -> str | None:
    """
    Chuyển đổi @handle → channel ID thông qua YouTube API.
    Trả về None nếu không tìm thấy.
    """
    try:
        resp = (
            youtube.channels()
            .list(part="id", forHandle=handle.lstrip("@"))
            .execute()
        )
        items = resp.get("items", [])
        if items:
            return items[0]["id"]
        log.warning(f"  ⚠ Không tìm thấy channel cho: {handle}")
        return None
    except Exception as exc:
        log.warning(f"  ⚠ Không resolve được {handle}: {exc}")
        return None


def fetch_youtube_videos() -> list[dict[str, Any]]:
    """
    Lấy video mới (7 ngày qua) từ các channel, kèm signal_score = views/ngày.

    Returns:
        List[dict] với keys: video_id, handle, channel_title, title,
                              published_at, view_count, like_count,
                              days_since, views_per_day, url
        Sắp xếp theo views_per_day giảm dần.
    """
    if not YOUTUBE_API_KEY:
        log.warning("[YouTube] YOUTUBE_API_KEY chưa được set — bỏ qua bước này.\n")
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
            # 1. Tìm video mới nhất trong 7 ngày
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
                log.info("  → Không có video mới trong 7 ngày")
                continue

            # 2. Lấy stats chi tiết cho từng video
            stats_resp = (
                youtube.videos()
                .list(part="snippet,statistics", id=",".join(video_ids))
                .execute()
            )

            batch_videos: list[dict[str, Any]] = []
            for item in stats_resp.get("items", []):
                snippet = item["snippet"]
                stats   = item.get("statistics", {})

                pub_str  = snippet["publishedAt"]
                pub_dt   = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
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
            log.info(f"  → {len(batch_videos)} video | top views/ngày: {top_vpd:,.0f}")
            videos.extend(batch_videos)

            time.sleep(0.5)  # tránh quota burst

        except Exception as exc:
            log.error(f"  ✗ YouTube {handle}: {exc}")

    # Sắp xếp theo views/ngày giảm dần → video viral lên đầu
    videos.sort(key=lambda v: v["views_per_day"], reverse=True)
    log.info(f"[YouTube] Tổng cộng: {len(videos)} video\n")
    return videos


# ─────────────────────────────────────────────────────────────────────────────
# Summary helpers
# ─────────────────────────────────────────────────────────────────────────────

def _print_summary(payload: dict[str, Any]) -> None:
    """In tóm tắt nhanh ra console sau khi chạy xong."""
    articles = payload["rss_articles"]
    trends   = payload["google_trends"]
    videos   = payload["youtube_videos"]

    sep = "─" * 60
    log.info(sep)
    log.info("TỔNG KẾT")
    log.info(sep)

    log.info(f"RSS    : {len(articles)} bài mới trong 24h")
    if articles:
        log.info(f"  Top bài: {articles[0]['title'][:70]}…")

    log.info(f"Trends : {len(trends)} keywords")
    hot = [t for t in trends if t["signal_score"] != "Bình thường"]
    for t in hot:
        log.info(f"  {t['signal_score']:12s}  {t['keyword']}  ({t['pct_change']:+.1f}%)")

    log.info(f"YouTube: {len(videos)} video")
    if videos:
        top = videos[0]
        log.info(
            f"  Top viral: {top['title'][:55]}… "
            f"({top['views_per_day']:,.0f} views/ngày)"
        )

    log.info(sep)


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main() -> dict[str, Any]:
    log.info("=" * 60)
    log.info("  CONTENT PIPELINE — BĐS PERSONAL BRAND")
    log.info(f"  {datetime.now().strftime('%A, %d/%m/%Y %H:%M:%S')}")
    log.info("=" * 60 + "\n")

    OUTPUT_DIR.mkdir(exist_ok=True)

    payload: dict[str, Any] = {
        "collected_at":   datetime.now(tz=timezone.utc).isoformat(),
        "rss_articles":   fetch_rss_articles(),
        "google_trends":  fetch_google_trends(),
        "youtube_videos": fetch_youtube_videos(),
    }

    # Lưu kết quả ra file JSON theo ngày
    date_str = datetime.now().strftime("%Y-%m-%d")
    out_path = OUTPUT_DIR / f"pipeline_{date_str}.json"
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _print_summary(payload)
    log.info(f"Đã lưu → {out_path}")

    return payload


if __name__ == "__main__":
    main()
