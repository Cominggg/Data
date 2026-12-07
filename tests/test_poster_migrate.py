"""포스터 R2 이전 — repository 조회·조건부 UPDATE와 scheduler 잡·CLI 단위 테스트."""

import logging
from unittest.mock import MagicMock, call, patch

import pytest
import requests
from sqlalchemy.exc import SQLAlchemyError

from collectors.poster import PosterCopyError
from db.repository import (
    get_concerts_for_poster_migrate,
    save_concerts,
    update_concert_poster_url,
)
from scheduler import (
    _build_scheduler,
    _copy_new_posters,
    _migrate_poster,
    collect_and_save_concert,
    main,
    report_poster_migrate_targets,
    run_new_concert_collect,
    run_poster_migrate,
)

_BASE = "https://img.example.com"


def _session_ctx(mock_session):
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=mock_session)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


# ─── repository ──────────────────────────────────────────────────────────────


class TestGetConcertsForPosterMigrate:
    def _run(self, rows, *args, **kwargs):
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchall.return_value = rows
        with patch("db.repository.get_session", return_value=_session_ctx(mock_session)):
            result = get_concerts_for_poster_migrate(*args, **kwargs)
        return result, mock_session.execute.call_args

    def test_selects_non_r2_posters_by_id_asc(self):
        result, executed = self._run([(1, "http://a/p.gif"), (3, "https://b/p.jpg")], _BASE)

        sql = str(executed.args[0])
        assert "poster_url IS NOT NULL" in sql
        assert "poster_url NOT LIKE :prefix" in sql
        assert "ORDER BY id" in sql
        assert "LIMIT" not in sql
        assert "status" not in sql  # 상태 무관 (숨김 포함)
        assert executed.args[1] == {"prefix": "https://img.example.com/%"}
        assert result == [
            {"concert_id": 1, "poster_url": "http://a/p.gif"},
            {"concert_id": 3, "poster_url": "https://b/p.jpg"},
        ]

    def test_excludes_empty_poster_url(self):
        """빈 문자열 poster_url은 대상에서 빠져야 한다 (매일 실패 반복 방지)."""
        _, executed = self._run([], _BASE)

        assert "poster_url <> ''" in str(executed.args[0])

    def test_applies_limit(self):
        _, executed = self._run([], _BASE, limit=5)

        assert "LIMIT :limit" in str(executed.args[0])
        assert executed.args[1]["limit"] == 5

    def test_escapes_like_wildcards_in_base_url(self):
        _, executed = self._run([], "https://img_x.example.com")

        assert executed.args[1]["prefix"] == "https://img\\_x.example.com/%"


class TestUpdateConcertPosterUrl:
    def _run(self, rowcount):
        mock_session = MagicMock()
        mock_session.execute.return_value.rowcount = rowcount
        with patch("db.repository.get_session", return_value=_session_ctx(mock_session)):
            result = update_concert_poster_url(7, "http://old", "https://new")
        return result, mock_session.execute.call_args

    def test_conditional_update_on_old_url(self):
        result, executed = self._run(1)

        sql = str(executed.args[0])
        assert "SET poster_url = :new" in sql
        assert "WHERE id = :id AND poster_url = :old" in sql
        assert executed.args[1] == {"new": "https://new", "id": 7, "old": "http://old"}
        assert result is True

    def test_returns_false_when_no_row_updated(self):
        result, _ = self._run(0)
        assert result is False


# ─── scheduler: _migrate_poster ──────────────────────────────────────────────


class TestMigratePoster:
    def test_migrated_when_copy_and_update_succeed(self):
        with (
            patch("scheduler.poster.copy_to_r2", return_value=("k", f"{_BASE}/k")),
            patch("scheduler.update_concert_poster_url", return_value=True) as mock_update,
            patch("scheduler.poster.delete") as mock_delete,
        ):
            assert _migrate_poster(1, "http://old") == "migrated"

        mock_update.assert_called_once_with(1, "http://old", f"{_BASE}/k")
        mock_delete.assert_not_called()

    def test_deletes_uploaded_object_when_url_changed_meanwhile(self):
        with (
            patch("scheduler.poster.copy_to_r2", return_value=("k", f"{_BASE}/k")),
            patch("scheduler.update_concert_poster_url", return_value=False),
            patch("scheduler.poster.delete") as mock_delete,
        ):
            assert _migrate_poster(1, "http://old") == "skipped"

        mock_delete.assert_called_once_with("k")

    @pytest.mark.parametrize(
        "error", [PosterCopyError("HTTP 404"), requests.Timeout("t"), RuntimeError("r2")]
    )
    def test_failed_keeps_original_without_db_update(self, error, caplog):
        with (
            patch("scheduler.poster.copy_to_r2", side_effect=error),
            patch("scheduler.update_concert_poster_url") as mock_update,
            caplog.at_level(logging.WARNING, logger="scheduler"),
        ):
            assert _migrate_poster(1, "http://old") == "failed"

        mock_update.assert_not_called()
        assert "concert_id=1" in caplog.text

    def test_deletes_uploaded_object_when_db_update_raises(self):
        with (
            patch("scheduler.poster.copy_to_r2", return_value=("k", f"{_BASE}/k")),
            patch("scheduler.update_concert_poster_url", side_effect=RuntimeError("db")),
            patch("scheduler.poster.delete") as mock_delete,
        ):
            assert _migrate_poster(1, "http://old") == "failed"

        mock_delete.assert_called_once_with("k")

    def test_delete_failure_is_absorbed(self):
        with (
            patch("scheduler.poster.copy_to_r2", return_value=("k", f"{_BASE}/k")),
            patch("scheduler.update_concert_poster_url", return_value=False),
            patch("scheduler.poster.delete", side_effect=RuntimeError("r2")),
        ):
            assert _migrate_poster(1, "http://old") == "skipped"


# ─── scheduler: run_poster_migrate ───────────────────────────────────────────


class TestRunPosterMigrate:
    def test_skips_with_warning_when_env_missing(self, caplog):
        with (
            patch("scheduler.poster.missing_env", return_value=["R2_BUCKET"]),
            patch("scheduler.get_concerts_for_poster_migrate") as mock_targets,
            caplog.at_level(logging.WARNING, logger="scheduler"),
        ):
            run_poster_migrate()

        mock_targets.assert_not_called()
        assert "R2_BUCKET" in caplog.text

    def test_migrates_each_target_sequentially_with_interval(self, caplog):
        targets = [
            {"concert_id": 1, "poster_url": "u1"},
            {"concert_id": 2, "poster_url": "u2"},
            {"concert_id": 3, "poster_url": "u3"},
        ]
        with (
            patch("scheduler.poster.missing_env", return_value=[]),
            patch("scheduler.poster.public_base_url", return_value=_BASE),
            patch("scheduler.get_concerts_for_poster_migrate", return_value=targets) as m_t,
            patch(
                "scheduler._migrate_poster", side_effect=["migrated", "failed", "skipped"]
            ) as mock_migrate,
            patch("scheduler.time.sleep") as mock_sleep,
            caplog.at_level(logging.INFO, logger="scheduler"),
        ):
            run_poster_migrate(limit=10)

        m_t.assert_called_once_with(_BASE, 10)
        assert mock_migrate.call_args_list == [call(1, "u1"), call(2, "u2"), call(3, "u3")]
        assert mock_sleep.call_args_list == [call(0.2), call(0.2)]
        assert "처리 3, 성공 1, 실패 1, 건너뜀 1" in caplog.text

    def test_defaults_to_all_targets(self):
        with (
            patch("scheduler.poster.missing_env", return_value=[]),
            patch("scheduler.poster.public_base_url", return_value=_BASE),
            patch("scheduler.get_concerts_for_poster_migrate", return_value=[]) as m_t,
        ):
            run_poster_migrate()

        m_t.assert_called_once_with(_BASE, None)


class TestReportPosterMigrateTargets:
    def test_logs_count_by_domain_without_changes(self, caplog):
        targets = [
            {"concert_id": 1, "poster_url": "http://www.kopis.or.kr/upload/a.gif"},
            {"concert_id": 2, "poster_url": "http://www.kopis.or.kr/upload/b.gif"},
            {"concert_id": 3, "poster_url": "https://ticket.example.com/c.jpg"},
        ]
        with (
            patch("scheduler.poster.public_base_url", return_value=_BASE),
            patch("scheduler.get_concerts_for_poster_migrate", return_value=targets),
            patch("scheduler.poster.copy_to_r2") as mock_copy,
            patch("scheduler.update_concert_poster_url") as mock_update,
            caplog.at_level(logging.INFO, logger="scheduler"),
        ):
            report_poster_migrate_targets(limit=None)

        mock_copy.assert_not_called()
        mock_update.assert_not_called()
        assert "대상: 3건" in caplog.text
        assert "www.kopis.or.kr: 2건" in caplog.text
        assert "ticket.example.com: 1건" in caplog.text

    def test_skips_when_public_base_url_missing(self):
        with (
            patch("scheduler.poster.public_base_url", return_value=None),
            patch("scheduler.get_concerts_for_poster_migrate") as m_t,
        ):
            report_poster_migrate_targets()

        m_t.assert_not_called()


# ─── scheduler: 등록·CLI ─────────────────────────────────────────────────────


class TestPosterMigrateSchedule:
    def test_registered_daily_at_0450(self):
        jobs = [j for j in _build_scheduler().get_jobs() if j.func is run_poster_migrate]

        assert len(jobs) == 1
        fields = {f.name: str(f) for f in jobs[0].trigger.fields}
        assert fields["hour"] == "4"
        assert fields["minute"] == "50"
        assert fields["day_of_week"] == "*"


class TestPosterMigrateCli:
    def _main(self, argv):
        with (
            patch("sys.argv", ["scheduler.py", *argv]),
            patch("scheduler._migrate_legacy_checkpoint"),
            patch("scheduler._attach_file_handler"),
            patch("scheduler.run_poster_migrate") as mock_run,
            patch("scheduler.report_poster_migrate_targets") as mock_report,
        ):
            main()
        return mock_run, mock_report

    def test_migrate_posters_runs_with_limit(self):
        mock_run, mock_report = self._main(["migrate-posters", "--limit", "20"])

        mock_run.assert_called_once_with(limit=20)
        mock_report.assert_not_called()

    def test_migrate_posters_without_limit_runs_all(self):
        mock_run, _ = self._main(["migrate-posters"])
        mock_run.assert_called_once_with(limit=None)

    def test_dry_run_only_reports(self):
        mock_run, mock_report = self._main(["migrate-posters", "--dry-run", "--limit", "3"])

        mock_run.assert_not_called()
        mock_report.assert_called_once_with(limit=3)

    def test_run_job_poster_migrate(self):
        mock_run, _ = self._main(["run-job", "--job", "poster-migrate"])
        mock_run.assert_called_once_with()


# ─── 신규 공연 저장 직후 복사 ────────────────────────────────────────────────


def _concert(**kwargs) -> dict:
    base = {
        "kopis_id": "PF1",
        "prfnm": "공연",
        "prfcast": None,
        "prfpdfrom": "2026-01-01",
        "prfpdto": "2026-01-02",
        "fcltynm": "장소",
        "prfstate": "공연예정",
        "updatedate": "2025-12-01",
        "poster_url": "http://www.kopis.or.kr/upload/pfmPoster/PF_1.gif",
        "price": None,
        "relates": [],
    }
    base.update(kwargs)
    return base


class TestSaveConcertsMarksNewRows:
    def _save(self, concert, fetchone_side_effect):
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.side_effect = fetchone_side_effect
        with patch("db.repository.get_session", return_value=_session_ctx(mock_session)):
            save_concerts([concert])
        return concert

    def test_sets_new_concert_id_on_insert(self):
        # 제목·기간 중복 없음 → INSERT RETURNING id=11
        concert = self._save(_concert(), [None, (11,)])
        assert concert["_new_concert_id"] == 11

    def test_not_set_when_kopis_id_already_exists(self):
        # 중복 없음 → INSERT ON CONFLICT DO NOTHING(None) → 기존 id 조회
        concert = self._save(_concert(), [None, None, (5,)])
        assert "_new_concert_id" not in concert

    def test_not_set_when_linked_to_existing_title_match(self):
        concert = self._save(_concert(), [(99,)])
        assert "_new_concert_id" not in concert

    def test_not_set_when_session_fails(self):
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.side_effect = [None, (11,)]
        ctx = _session_ctx(mock_session)
        ctx.__exit__ = MagicMock(side_effect=SQLAlchemyError("commit failed"))
        concert = _concert()
        with patch("db.repository.get_session", return_value=ctx):
            save_concerts([concert])

        assert "_new_concert_id" not in concert


class TestCopyNewPosters:
    def test_migrates_only_new_concerts_with_poster(self):
        concerts = [
            _concert(_new_concert_id=1),
            _concert(kopis_id="PF2"),  # 기존 공연
            _concert(kopis_id="PF3", _new_concert_id=3, poster_url=None),
            _concert(kopis_id="PF4", _new_concert_id=4, poster_url="https://cdn/p.jpg"),
        ]
        with (
            patch("scheduler.poster.missing_env", return_value=[]),
            patch("scheduler._migrate_poster", return_value="migrated") as mock_migrate,
            patch("scheduler.time.sleep") as mock_sleep,
        ):
            _copy_new_posters(concerts)

        assert mock_migrate.call_args_list == [
            call(1, "http://www.kopis.or.kr/upload/pfmPoster/PF_1.gif"),
            call(4, "https://cdn/p.jpg"),
        ]
        assert mock_sleep.call_args_list == [call(0.2)]

    def test_skips_with_warning_when_env_missing(self, caplog):
        with (
            patch("scheduler.poster.missing_env", return_value=["R2_ACCOUNT_ID"]),
            patch("scheduler._migrate_poster") as mock_migrate,
            caplog.at_level(logging.WARNING, logger="scheduler"),
        ):
            _copy_new_posters([_concert(_new_concert_id=1)])

        mock_migrate.assert_not_called()
        assert "R2_ACCOUNT_ID" in caplog.text

    def test_no_env_warning_when_nothing_new(self, caplog):
        with (
            patch("scheduler.poster.missing_env", return_value=["R2_BUCKET"]),
            caplog.at_level(logging.WARNING, logger="scheduler"),
        ):
            _copy_new_posters([_concert()])

        assert caplog.text == ""


class TestCopyCalledAfterSave:
    def test_batch_collect_copies_after_save(self):
        new_concert = _concert(kopis_id="PF999")
        order = []
        with (
            patch("scheduler.kopis.collect", return_value=[new_concert]),
            patch("scheduler.get_existing_kopis_ids", return_value=set()),
            patch("scheduler.get_all_aliases", return_value=[]),
            patch("scheduler.has_match", return_value=True),
            patch("scheduler.save_concerts", side_effect=lambda *a, **k: order.append("save")),
            patch("scheduler._copy_new_posters", side_effect=lambda c: order.append(("copy", c))),
            patch("scheduler.get_unmatched_concerts", return_value=[]),
            patch("scheduler.get_concert_ids_by_kopis_ids", return_value={}),
            patch("scheduler.update_artist_is_coming"),
            patch("scheduler._load_last_collect_date", return_value=None),
            patch("scheduler._save_last_collect_date"),
        ):
            run_new_concert_collect()

        assert order == ["save", ("copy", [new_concert])]

    def test_single_collect_copies_after_save(self):
        concert = _concert(kopis_id="PF1")
        with (
            patch("scheduler.kopis.collect_by_id", return_value=concert),
            patch("scheduler.save_concerts", return_value=set()),
            patch("scheduler._copy_new_posters") as mock_copy,
            patch(
                "scheduler.get_concert_by_kopis_id",
                return_value={"concert_id": 1, "title": "공연", "cast": None},
            ),
            patch("scheduler.get_all_aliases", return_value=[]),
            patch("scheduler.match_concert", return_value=([], None)),
        ):
            collect_and_save_concert("PF1")

        mock_copy.assert_called_once_with([concert])
