import logging
import os
from typing import Optional

import requests

logger = logging.getLogger(__name__)

DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")

_MAX_CONTENT_LEN = 2000  # 디스코드 메시지 길이 제한. 넘으면 전송이 거부된다


def _append_suspects(content: str, suspects: list) -> str:
    """중복 의심 공연을 한 줄씩 덧붙인다. 길이 제한을 넘는 나머지는 건수만 적는다."""
    content += f"\n⚠️ 중복 의심 공연 {len(suspects)}건"
    for i, s in enumerate(suspects):
        line = f"\n- ID {s['concert_id']} | {s['title']} | {s['start_date']} ~ {s['end_date']}"
        rest = f"\n- 외 {len(suspects) - i}건"
        if len(content) + len(line) + len(rest) > _MAX_CONTENT_LEN:
            return content + rest
        content += line
    return content


def notify_new_concert(title: str, artist_names: list, suspects: Optional[list] = None) -> None:
    """신규 수집 공연 1건에 대해 디스코드 웹훅으로 알림을 보낸다.

    suspects(get_duplicate_suspects 결과)가 있으면 공연 ID·공연명·기간을 같은 알림에 덧붙인다.

    DISCORD_WEBHOOK_URL 미설정 시 경고 로그만 남기고 종료한다 (KOPIS_API_KEY 등과 달리
    선택 값이므로 ValueError를 던지지 않는다). 전송 실패도 예외를 절대 전파하지 않는다 —
    알림 실패가 수집 파이프라인을 중단시키면 안 되기 때문이다.
    """
    if not DISCORD_WEBHOOK_URL:
        logger.warning("DISCORD_WEBHOOK_URL 미설정 — 알림 생략: %s", title)
        return
    content = f"{title} - {', '.join(artist_names)}"
    if suspects:
        content = _append_suspects(content, suspects)
    try:
        requests.post(DISCORD_WEBHOOK_URL, json={"content": content}, timeout=10)
    except Exception as e:
        logger.warning("디스코드 알림 전송 실패: %s", e)
