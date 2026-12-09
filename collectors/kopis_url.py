import re
from typing import Optional

_KOPIS_HTTP_RE = re.compile(r"^http://(www\.)?kopis\.or\.kr/")


def to_https_url(url: Optional[str]) -> Optional[str]:
    """http://(www.)kopis.or.kr/ 주소를 https://kopis.or.kr/로 바꾼다. 그 외 주소는 그대로 둔다."""
    if not url:
        return url
    return _KOPIS_HTTP_RE.sub("https://kopis.or.kr/", url)
