import re
from unittest.mock import MagicMock, patch

import pytest
import requests

from collectors import poster
from collectors.poster import PosterCopyError, copy_to_r2, download, missing_env, upload

_R2_ENV = {
    "R2_ACCOUNT_ID": "acc",
    "R2_ACCESS_KEY_ID": "key",
    "R2_SECRET_ACCESS_KEY": "secret",
    "R2_BUCKET": "coming-images",
    "IMAGE_PUBLIC_BASE_URL": "https://img.example.com/",
}


@pytest.fixture()
def r2_env(monkeypatch):
    for key, val in _R2_ENV.items():
        monkeypatch.setenv(key, val)


@pytest.fixture()
def mock_s3(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(poster, "_client", lambda: client)
    return client


def _response(status=200, content_type="image/jpeg", body=b"img", length=None):
    resp = MagicMock()
    resp.status_code = status
    headers = {"Content-Type": content_type} if content_type is not None else {}
    if length is not None:
        headers["Content-Length"] = str(length)
    resp.headers = headers
    resp.iter_content.return_value = [body]
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class TestMissingEnv:
    def test_returns_empty_when_all_set(self, r2_env):
        assert missing_env() == []

    def test_lists_unset_keys(self, r2_env, monkeypatch):
        monkeypatch.delenv("R2_BUCKET")
        monkeypatch.setenv("IMAGE_PUBLIC_BASE_URL", "")
        assert missing_env() == ["R2_BUCKET", "IMAGE_PUBLIC_BASE_URL"]


class TestDownload:
    def test_returns_bytes_and_content_type(self):
        resp = _response(content_type="image/png; charset=binary", body=b"\x89PNG")
        with patch("collectors.poster.requests.get", return_value=resp):
            assert download("https://cdn.example.com/p.png") == (b"\x89PNG", "image/png")

    def test_rewrites_kopis_http_to_https_with_timeout(self):
        with patch("collectors.poster.requests.get", return_value=_response()) as mock_get:
            download("http://www.kopis.or.kr/upload/pfmPoster/PF_1.gif")

        assert mock_get.call_args.args[0] == "https://kopis.or.kr/upload/pfmPoster/PF_1.gif"
        assert mock_get.call_args.kwargs["timeout"] == 30

    def test_sends_custom_user_agent(self):
        """KOPIS가 python-requests 기본 UA를 거부하므로 지정한 UA로 요청해야 한다."""
        with patch("collectors.poster.requests.get", return_value=_response()) as mock_get:
            download("https://kopis.or.kr/upload/pfmPoster/PF_1.jpg")

        assert mock_get.call_args.kwargs["headers"] == {
            "User-Agent": "Mozilla/5.0 (compatible; ComingPosterFetcher/1.0; +https://www.comingg.com)"
        }
        assert mock_get.call_args.kwargs.get("allow_redirects", True) is True

    @pytest.mark.parametrize("content_type", ["image/jpeg", "image/png", "image/webp", "image/gif"])
    def test_accepts_allowed_types(self, content_type):
        with patch(
            "collectors.poster.requests.get", return_value=_response(content_type=content_type)
        ):
            assert download("https://x/p")[1] == content_type

    @pytest.mark.parametrize(
        "body,expected",
        [
            (b"\xff\xd8\xff\xe0\x00\x10JFIF", "image/jpeg"),
            (b"\x89PNG\r\n\x1a\n\x00\x00", "image/png"),
            (b"GIF87a\x01\x00", "image/gif"),
            (b"GIF89a\x01\x00", "image/gif"),
            (b"RIFF\x24\x00\x00\x00WEBPVP8 ", "image/webp"),
        ],
    )
    def test_octet_stream_uses_file_signature(self, body, expected):
        """application/octet-stream이면 파일 시그니처로 형식을 정해야 한다 (KOPIS .jfif)."""
        resp = _response(content_type="application/octet-stream", body=body)
        with patch("collectors.poster.requests.get", return_value=resp):
            assert download("https://x/p.jfif") == (body, expected)

    @pytest.mark.parametrize(
        "body", [b"<html>oops</html>", b"RIFF\x24\x00\x00\x00WAVEfmt ", b"\xff\xd8", b""]
    )
    def test_octet_stream_rejects_unknown_signature(self, body):
        resp = _response(content_type="application/octet-stream", body=body)
        with patch("collectors.poster.requests.get", return_value=resp):
            with pytest.raises(PosterCopyError, match="시그니처"):
                download("https://x/p.bin")

    def test_octet_stream_upload_uses_sniffed_type(self, r2_env, mock_s3):
        """판별한 형식이 저장 Content-Type·확장자가 되어야 한다."""
        body = b"\xff\xd8\xff\xe0JFIF"
        resp = _response(content_type="application/octet-stream", body=body)
        with patch("collectors.poster.requests.get", return_value=resp):
            key, _ = copy_to_r2(62, "http://www.kopis.or.kr/upload/pfmPoster/PF_62.jfif")

        assert key.startswith("concerts/posters/data/62/") and key.endswith(".jpg")
        assert mock_s3.put_object.call_args.kwargs["ContentType"] == "image/jpeg"

    def test_treats_image_jpg_as_jpeg(self):
        """비표준 image/jpg는 image/jpeg로 취급해야 한다 (확장자 jpg)."""
        resp = _response(content_type="image/jpg")
        with patch("collectors.poster.requests.get", return_value=resp):
            assert download("https://x/p")[1] == "image/jpeg"

    @pytest.mark.parametrize("content_type", ["text/html", "image/heic", "", None])
    def test_rejects_other_types(self, content_type):
        with patch(
            "collectors.poster.requests.get", return_value=_response(content_type=content_type)
        ):
            with pytest.raises(PosterCopyError):
                download("https://x/p")

    @pytest.mark.parametrize("status", [404, 410, 500])
    def test_rejects_http_error(self, status):
        with patch("collectors.poster.requests.get", return_value=_response(status=status)):
            with pytest.raises(PosterCopyError):
                download("https://x/p")

    def test_rejects_content_length_over_10mb(self):
        resp = _response(length=10 * 1024 * 1024 + 1)
        with patch("collectors.poster.requests.get", return_value=resp):
            with pytest.raises(PosterCopyError):
                download("https://x/p")
        resp.iter_content.assert_not_called()

    def test_rejects_body_over_10mb_without_content_length(self):
        resp = _response()
        resp.iter_content.return_value = [b"a" * (5 * 1024 * 1024), b"a" * (5 * 1024 * 1024 + 1)]
        with patch("collectors.poster.requests.get", return_value=resp):
            with pytest.raises(PosterCopyError):
                download("https://x/p")

    def test_accepts_exactly_10mb(self):
        resp = _response(body=b"a" * (10 * 1024 * 1024))
        with patch("collectors.poster.requests.get", return_value=resp):
            assert len(download("https://x/p")[0]) == 10 * 1024 * 1024

    def test_rejects_when_total_time_exceeds_30s(self):
        """청크가 계속 와도 연결부터 합계 30초를 넘기면 실패해야 한다."""
        resp = _response()
        resp.iter_content.return_value = [b"a", b"b", b"c"]
        with (
            patch("collectors.poster.requests.get", return_value=resp),
            patch("collectors.poster.time.monotonic", side_effect=[0.0, 10.0, 29.9, 30.1]),
        ):
            with pytest.raises(PosterCopyError, match="30초"):
                download("https://x/p")

    def test_accepts_within_30s_total(self):
        resp = _response()
        resp.iter_content.return_value = [b"a", b"b"]
        with (
            patch("collectors.poster.requests.get", return_value=resp),
            patch("collectors.poster.time.monotonic", side_effect=[0.0, 15.0, 30.0]),
        ):
            assert download("https://x/p")[0] == b"ab"

    def test_propagates_network_error(self):
        with patch("collectors.poster.requests.get", side_effect=requests.ConnectionError("down")):
            with pytest.raises(requests.RequestException):
                download("https://x/p")


class TestUpload:
    @pytest.mark.parametrize(
        "content_type,ext",
        [("image/jpeg", "jpg"), ("image/png", "png"), ("image/webp", "webp"), ("image/gif", "gif")],
    )
    def test_puts_original_bytes_under_data_key(self, r2_env, mock_s3, content_type, ext):
        key = upload(42, b"raw", content_type)

        assert re.fullmatch(rf"concerts/posters/data/42/[0-9a-f\-]{{36}}\.{ext}", key), key
        mock_s3.put_object.assert_called_once_with(
            Bucket="coming-images", Key=key, Body=b"raw", ContentType=content_type
        )

    def test_uses_new_uuid_each_time(self, r2_env, mock_s3):
        assert upload(1, b"a", "image/jpeg") != upload(1, b"a", "image/jpeg")


class TestCopyToR2:
    def test_returns_key_and_public_url(self, r2_env, mock_s3):
        with patch(
            "collectors.poster.requests.get", return_value=_response(content_type="image/gif")
        ):
            key, url = copy_to_r2(7, "http://kopis.or.kr/upload/pfmPoster/PF_7.gif")

        assert key.startswith("concerts/posters/data/7/") and key.endswith(".gif")
        assert url == f"https://img.example.com/{key}"

    def test_does_not_upload_when_download_fails(self, r2_env, mock_s3):
        with patch(
            "collectors.poster.requests.get", return_value=_response(content_type="text/html")
        ):
            with pytest.raises(PosterCopyError):
                copy_to_r2(7, "https://x/p")
        mock_s3.put_object.assert_not_called()


class TestDelete:
    def test_deletes_object_in_bucket(self, r2_env, mock_s3):
        poster.delete("concerts/posters/data/1/a.jpg")
        mock_s3.delete_object.assert_called_once_with(
            Bucket="coming-images", Key="concerts/posters/data/1/a.jpg"
        )


class TestClient:
    def test_builds_r2_endpoint_client_once(self, r2_env, monkeypatch):
        monkeypatch.setattr(poster, "_s3_client", None)
        with patch("collectors.poster.boto3.session.Session") as mock_session_cls:
            poster._client()
            poster._client()

        mock_session_cls.assert_called_once_with()
        mock_client = mock_session_cls.return_value.client
        mock_client.assert_called_once()
        assert mock_client.call_args.args == ("s3",)
        assert (
            mock_client.call_args.kwargs["endpoint_url"] == "https://acc.r2.cloudflarestorage.com"
        )
        assert mock_client.call_args.kwargs["region_name"] == "auto"

    def test_concurrent_calls_create_single_client(self, r2_env, monkeypatch):
        import threading
        import time

        monkeypatch.setattr(poster, "_s3_client", None)

        def slow_session():
            time.sleep(0.05)  # 생성 중 다른 스레드가 끼어들 여지를 준다
            return MagicMock()

        with patch("collectors.poster.boto3.session.Session", side_effect=slow_session) as m:
            threads = [threading.Thread(target=poster._client) for _ in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        assert m.call_count == 1


class TestImportIndependence:
    def test_imports_without_kopis_module(self, monkeypatch):
        """poster 모듈은 kopis 모듈(KOPIS_API_KEY 필수)을 import하지 않아야 한다."""
        import importlib
        import sys

        monkeypatch.delenv("KOPIS_API_KEY", raising=False)
        for name in ("collectors.kopis", "collectors.poster"):
            monkeypatch.delitem(sys.modules, name, raising=False)

        importlib.import_module("collectors.poster")

        assert "collectors.kopis" not in sys.modules
