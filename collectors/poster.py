"""공연 포스터 원본을 Cloudflare R2로 복사한다.

R2 환경 변수가 하나라도 없으면 복사를 건너뛴다 — 호출 쪽이 missing_env()로 확인하고
경고 로그를 남긴다 (수집 자체는 계속).
"""

import logging
import os
import threading
import time
import uuid
from typing import List, Optional, Tuple

import boto3
import requests
from dotenv import load_dotenv

from collectors.kopis_url import to_https_url

load_dotenv()

logger = logging.getLogger(__name__)

_ENV_KEYS = (
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET",
    "IMAGE_PUBLIC_BASE_URL",
)
_EXT_BY_CONTENT_TYPE = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}
_CONTENT_TYPE_ALIASES = {"image/jpg": "image/jpeg"}  # 비표준 표기를 jpeg로 취급
_OCTET_STREAM = "application/octet-stream"  # KOPIS .jfif 포스터 — 시그니처로 형식을 정한다
_MAX_BYTES = 10 * 1024 * 1024
_TIMEOUT = 30
_KEY_PREFIX = "concerts/posters/data"
# KOPIS는 requests 기본 UA(python-requests/x)에 HTTP 400을 준다
_USER_AGENT = "Mozilla/5.0 (compatible; ComingPosterFetcher/1.0; +https://www.comingg.com)"

_s3_client = None
_s3_client_lock = threading.Lock()


class PosterCopyError(Exception):
    """내려받은 응답이 포스터로 쓸 수 없을 때 (HTTP 오류·허용 밖 형식·10MB 초과)."""


def missing_env() -> List[str]:
    """설정되지 않은 R2 환경 변수 이름 목록. 비어 있으면 복사할 수 있다."""
    return [key for key in _ENV_KEYS if not os.environ.get(key)]


def public_base_url() -> Optional[str]:
    """IMAGE_PUBLIC_BASE_URL (끝 '/' 제거). 미설정 시 None."""
    base = os.environ.get("IMAGE_PUBLIC_BASE_URL")
    return base.rstrip("/") if base else None


def _client():
    """R2 클라이언트를 1회 만든다. 스케줄러·API 스레드가 동시에 불러도 한 번만 생성한다.

    boto3 기본 세션(boto3.client)은 스레드 안전하지 않아 전용 Session에서 만든다.
    """
    global _s3_client
    with _s3_client_lock:
        if _s3_client is None:
            _s3_client = boto3.session.Session().client(
                "s3",
                endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
                aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
                aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
                region_name="auto",
            )
        return _s3_client


def _sniff_content_type(body: bytes) -> Optional[str]:
    """파일 시그니처로 이미지 형식을 판별한다. 판별되지 않으면 None."""
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    return None


def download(url: str) -> Tuple[bytes, str]:
    """포스터 원본을 내려받아 (바이트, Content-Type)을 반환한다.

    http://(www.)kopis.or.kr/ 주소는 https://kopis.or.kr/로 바꿔 요청하고 리다이렉트를 따라간다.
    Content-Type이 application/octet-stream이면 파일 시그니처로 형식을 정한다.
    HTTP 오류·허용 밖 Content-Type(시그니처 판별 실패 포함)·10MB 초과·
    연결부터 끝까지 합계 30초 초과는 PosterCopyError.
    requests의 timeout은 읽기 1회당 대기라 전체 시간은 청크마다 직접 확인한다.
    """
    started = time.monotonic()
    with requests.get(
        to_https_url(url),
        headers={"User-Agent": _USER_AGENT},
        timeout=_TIMEOUT,
        stream=True,
    ) as response:
        if response.status_code >= 400:
            raise PosterCopyError(f"HTTP {response.status_code}")
        content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        content_type = _CONTENT_TYPE_ALIASES.get(content_type, content_type)
        if content_type not in _EXT_BY_CONTENT_TYPE and content_type != _OCTET_STREAM:
            raise PosterCopyError(f"허용 밖 형식: {content_type or '(없음)'}")
        length = response.headers.get("Content-Length")
        if length and length.isdigit() and int(length) > _MAX_BYTES:
            raise PosterCopyError(f"10MB 초과: {length}바이트")
        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if time.monotonic() - started > _TIMEOUT:
                raise PosterCopyError(f"다운로드 {_TIMEOUT}초 초과")
            total += len(chunk)
            if total > _MAX_BYTES:
                raise PosterCopyError("10MB 초과")
            chunks.append(chunk)
    body = b"".join(chunks)
    if content_type == _OCTET_STREAM:
        content_type = _sniff_content_type(body)
        if content_type is None:
            raise PosterCopyError(f"{_OCTET_STREAM} 시그니처 판별 실패")
    return body, content_type


def upload(concert_id: int, body: bytes, content_type: str) -> str:
    """바이트를 그대로 R2에 올리고 객체 키를 반환한다."""
    key = f"{_KEY_PREFIX}/{concert_id}/{uuid.uuid4()}.{_EXT_BY_CONTENT_TYPE[content_type]}"
    _client().put_object(
        Bucket=os.environ["R2_BUCKET"], Key=key, Body=body, ContentType=content_type
    )
    return key


def delete(key: str) -> None:
    """R2 객체를 지운다."""
    _client().delete_object(Bucket=os.environ["R2_BUCKET"], Key=key)


def copy_to_r2(concert_id: int, url: str) -> Tuple[str, str]:
    """포스터를 내려받아 R2에 올리고 (객체 키, 공개 URL)을 반환한다.

    실패 시 PosterCopyError·requests.RequestException·botocore 예외를 그대로 전파한다.
    """
    body, content_type = download(url)
    key = upload(concert_id, body, content_type)
    return key, f"{public_base_url()}/{key}"
