"""notifier/discord.py 단위 테스트."""

import logging
from unittest.mock import patch

import requests

from notifier.discord import notify_new_concert


class TestNotifyNewConcert:
    def test_does_not_call_requests_when_webhook_url_not_set(self):
        """DISCORD_WEBHOOK_URL이 falsy면 requests.post가 호출되지 않아야 한다."""
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", ""),
            patch("notifier.discord.requests.post") as mock_post,
        ):
            notify_new_concert("NewJeans 내한공연", ["NewJeans"])

        mock_post.assert_not_called()

    def test_posts_webhook_with_expected_content(self):
        """webhook URL 설정 시 requests.post가 1회, 지정된 content로 호출되어야 한다."""
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/x"),
            patch("notifier.discord.requests.post") as mock_post,
        ):
            notify_new_concert("NewJeans 내한공연", ["NewJeans"])

        mock_post.assert_called_once_with(
            "https://discord.com/api/webhooks/x",
            json={"content": "NewJeans 내한공연 - NewJeans"},
            timeout=10,
        )

    def test_joins_multiple_artist_names_with_comma(self):
        """아티스트가 2명 이상이면 쉼표로 join되어야 한다."""
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/x"),
            patch("notifier.discord.requests.post") as mock_post,
        ):
            notify_new_concert("페스티벌", ["A", "B"])

        mock_post.assert_called_once_with(
            "https://discord.com/api/webhooks/x",
            json={"content": "페스티벌 - A, B"},
            timeout=10,
        )

    def test_swallows_exception_from_requests_post(self):
        """requests.post가 예외를 던져도 notify_new_concert는 예외 없이 반환해야 한다."""
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/x"),
            patch("notifier.discord.requests.post", side_effect=Exception("boom")),
        ):
            notify_new_concert("NewJeans 내한공연", ["NewJeans"])

    def test_logs_status_and_title_when_rejected(self, caplog):
        """Discord가 거부하면 상태 코드와 공연명을 남기고, 재시도하지 않아야 한다."""
        url = "https://discord.com/api/webhooks/1/secret-token"
        response = requests.Response()
        response.status_code = 429
        response.url = url
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", url),
            patch("notifier.discord.requests.post", return_value=response) as mock_post,
            caplog.at_level(logging.WARNING, logger="notifier.discord"),
        ):
            notify_new_concert("NewJeans 내한공연", ["NewJeans"])

        mock_post.assert_called_once()
        assert "429" in caplog.text
        assert "NewJeans 내한공연" in caplog.text
        assert "secret-token" not in caplog.text

    def test_exception_log_does_not_leak_webhook_url(self, caplog):
        url = "https://discord.com/api/webhooks/1/secret-token"
        error = requests.ConnectionError(f"Max retries exceeded with url: {url}")
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", url),
            patch("notifier.discord.requests.post", side_effect=error),
            caplog.at_level(logging.WARNING, logger="notifier.discord"),
        ):
            notify_new_concert("NewJeans 내한공연", ["NewJeans"])

        assert "ConnectionError" in caplog.text
        assert "secret-token" not in caplog.text


class TestNotifyDuplicateSuspects:
    def _content(self, suspects):
        with (
            patch("notifier.discord.DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/x"),
            patch("notifier.discord.requests.post") as mock_post,
        ):
            notify_new_concert("공연", ["A"], suspects)
        mock_post.assert_called_once()
        return mock_post.call_args.kwargs["json"]["content"]

    def _suspect(self, concert_id, title="의심 공연"):
        return {
            "concert_id": concert_id,
            "title": title,
            "start_date": "2027-01-01",
            "end_date": "2027-01-02",
        }

    def test_content_unchanged_when_no_suspect(self):
        assert self._content([]) == "공연 - A"

    def test_appends_single_suspect(self):
        assert self._content([self._suspect(3)]) == (
            "공연 - A\n⚠️ 중복 의심 공연 1건\n- ID 3 | 의심 공연 | 2027-01-01 ~ 2027-01-02"
        )

    def test_appends_all_suspects_in_one_message(self):
        content = self._content([self._suspect(3), self._suspect(4)])

        assert "중복 의심 공연 2건" in content
        assert "- ID 3 |" in content
        assert "- ID 4 |" in content

    def test_stays_within_discord_length_limit(self):
        """길이 제한을 넘으면 전송이 거부되므로, 못 적은 공연은 건수로 남겨야 한다."""
        content = self._content([self._suspect(i, "가" * 500) for i in range(10)])

        assert len(content) <= 2000
        assert "중복 의심 공연 10건" in content
        assert content.endswith("- 외 7건")
