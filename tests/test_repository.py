import logging
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import SQLAlchemyError

from db.repository import (
    get_artist_names_by_ids,
    get_completed_concerts,
    get_concert_ids_by_kopis_ids,
    get_duplicate_suspects,
    save_artists,
    save_concert_artist_candidates,
    save_concert_artists,
    save_concerts,
    save_setlists,
    update_artist_is_coming,
    update_concert_status_by_date,
    upsert_artist_url,
)


class TestSaveArtists:
    def _run(self, artists, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            save_artists(artists)

    def _make_session_mock(self, artist_id=1):
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = (artist_id,)
        return mock_session

    def test_inserts_into_artist_table(self):
        """아티스트 정보가 artist 테이블에 INSERT되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(
            [
                {
                    "mbid": "mbid-1",
                    "name": "Artist A",
                    "sort_name": "A, Artist",
                    "debut_date": "2010-01-01",
                    "aliases": [],
                    "url_rels": [],
                }
            ],
            mock_session,
        )

        first_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "INSERT INTO artist" in first_sql

    def test_on_conflict_mbid_do_nothing(self):
        """중복 mbid 시 ON CONFLICT DO NOTHING이 포함되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(
            [
                {
                    "mbid": "mbid-1",
                    "name": "Artist A",
                    "sort_name": "A, Artist",
                    "debut_date": None,
                    "aliases": [],
                    "url_rels": [],
                }
            ],
            mock_session,
        )

        first_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "ON CONFLICT" in first_sql

    def test_inserts_aliases(self):
        """alias 목록이 artist_alias 테이블에 INSERT되어야 한다."""
        mock_session = self._make_session_mock(artist_id=5)
        self._run(
            [
                {
                    "mbid": "mbid-1",
                    "name": "Artist A",
                    "sort_name": "A, Artist",
                    "debut_date": None,
                    "aliases": [
                        {"name": "아티스트 A", "locale": "ko"},
                        {"name": "アーティスト A", "locale": "ja"},
                    ],
                    "url_rels": [],
                }
            ],
            mock_session,
        )

        sqls = [str(c.args[0]) for c in mock_session.execute.call_args_list]
        assert any("INSERT INTO artist_alias" in s for s in sqls)
        alias_calls = [
            c for c in mock_session.execute.call_args_list if "artist_alias" in str(c.args[0])
        ]
        assert len(alias_calls) == 2

    def test_inserts_url_rels(self):
        """url_rels 목록이 artist_url 테이블에 INSERT되어야 한다."""
        mock_session = self._make_session_mock(artist_id=5)
        self._run(
            [
                {
                    "mbid": "mbid-1",
                    "name": "Artist A",
                    "sort_name": "A, Artist",
                    "debut_date": None,
                    "aliases": [],
                    "url_rels": [
                        {"type": "official homepage", "url": "https://example.com"},
                        {"type": "social network", "url": "https://twitter.com/artist"},
                    ],
                }
            ],
            mock_session,
        )

        url_calls = [
            c for c in mock_session.execute.call_args_list if "artist_url" in str(c.args[0])
        ]
        assert len(url_calls) == 2

    def test_falls_back_to_select_when_returning_is_none(self):
        """RETURNING id가 None(중복 충돌)이면 SELECT로 fallback해 alias를 정상 저장해야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.side_effect = [None, (7,)]
        self._run(
            [
                {
                    "mbid": "mbid-dup",
                    "name": "Dup Artist",
                    "sort_name": "Dup",
                    "debut_date": None,
                    "aliases": [{"name": "중복아티스트", "locale": "ko"}],
                    "url_rels": [],
                }
            ],
            mock_session,
        )

        alias_calls = [
            c for c in mock_session.execute.call_args_list if "artist_alias" in str(c.args[0])
        ]
        assert len(alias_calls) == 1

    def test_skips_artist_when_id_not_found(self):
        """RETURNING id가 없고 SELECT도 None이면 alias·url 삽입 없이 건너뛰어야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = None
        self._run(
            [
                {
                    "mbid": "mbid-x",
                    "name": "Ghost",
                    "sort_name": "Ghost",
                    "debut_date": None,
                    "aliases": [{"name": "고스트", "locale": "ko"}],
                    "url_rels": [],
                }
            ],
            mock_session,
        )

        sqls = [str(c.args[0]) for c in mock_session.execute.call_args_list]
        assert not any("artist_alias" in s for s in sqls)

    def test_handles_empty_list(self):
        """빈 리스트 입력 시 DB 호출 없이 종료되어야 한다."""
        mock_session = MagicMock()
        self._run([], mock_session)
        mock_session.execute.assert_not_called()

    def test_inserts_multiple_artists(self):
        """복수 아티스트가 모두 INSERT되어야 한다."""
        mock_session = self._make_session_mock()
        artists = [
            {
                "mbid": f"mbid-{i}",
                "name": f"Artist {i}",
                "sort_name": f"{i}",
                "debut_date": None,
                "aliases": [],
                "url_rels": [],
            }
            for i in range(3)
        ]
        self._run(artists, mock_session)

        artist_insert_calls = [
            c for c in mock_session.execute.call_args_list if "INSERT INTO artist" in str(c.args[0])
        ]
        assert len(artist_insert_calls) == 3


class TestGetArtistNamesByIds:
    def _run(self, artist_ids, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return get_artist_names_by_ids(artist_ids)

    def test_returns_empty_dict_without_db_call_for_empty_list(self):
        """artist_ids가 빈 리스트면 DB 조회 없이 {} 반환해야 한다."""
        mock_session = MagicMock()
        with patch("db.repository.get_session") as mock_get_session:
            result = get_artist_names_by_ids([])

        mock_get_session.assert_not_called()
        mock_session.execute.assert_not_called()
        assert result == {}

    def test_returns_id_to_name_dict(self):
        """조회된 (id, name) 행들을 {id: name} dict로 반환해야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchall.return_value = [
            (1, "아이유"),
            (2, "NewJeans"),
        ]
        result = self._run([1, 2], mock_session)

        assert result == {1: "아이유", 2: "NewJeans"}


class TestGetConcertIdsByKopisIds:
    def _run(self, kopis_ids, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return get_concert_ids_by_kopis_ids(kopis_ids)

    def test_returns_empty_dict_without_db_call_for_empty_list(self):
        """kopis_ids가 빈 리스트면 DB 조회 없이 {} 반환해야 한다."""
        mock_session = MagicMock()
        with patch("db.repository.get_session") as mock_get_session:
            result = get_concert_ids_by_kopis_ids([])

        mock_get_session.assert_not_called()
        mock_session.execute.assert_not_called()
        assert result == {}

    def test_returns_kopis_id_to_concert_id_dict(self):
        """조회된 (kopis_id, id) 행들을 {kopis_id: concert_id} dict로 반환해야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchall.return_value = [
            ("PF001", 10),
            ("PF002", 11),
        ]
        result = self._run(["PF001", "PF002"], mock_session)

        assert result == {"PF001": 10, "PF002": 11}


class TestUpsertArtistUrl:
    def _run(self, artist_id, url_type, url, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            upsert_artist_url(artist_id, url_type, url)

    def test_inserts_into_artist_url_table(self):
        """artist_url 테이블에 INSERT되어야 한다."""
        mock_session = MagicMock()
        self._run(5, "Spotify", "https://open.spotify.com/artist/abc123", mock_session)

        sql, params = mock_session.execute.call_args.args
        assert "INSERT INTO artist_url" in str(sql)
        assert params == {
            "artist_id": 5,
            "type": "Spotify",
            "url": "https://open.spotify.com/artist/abc123",
        }

    def test_on_conflict_artist_id_type_do_nothing(self):
        """(artist_id, type) 중복 시 ON CONFLICT DO NOTHING이 포함되어야 한다."""
        mock_session = MagicMock()
        self._run(5, "Spotify", "https://open.spotify.com/artist/abc123", mock_session)

        sql = str(mock_session.execute.call_args.args[0])
        assert "ON CONFLICT (artist_id, type) DO NOTHING" in sql


class TestGetCompletedConcerts:
    def _run(self, mock_rows):
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchall.return_value = mock_rows
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return get_completed_concerts(), mock_session

    def test_targets_concerts_without_setlist_mapping(self):
        """setlist 매핑이 없는 종료 공연만 대상으로 하는 조건이 SQL에 포함되어야 한다."""
        _, mock_session = self._run([])

        sql = " ".join(str(mock_session.execute.call_args.args[0]).split())
        assert "status = 'ENDED'" in sql
        assert "NOT EXISTS ( SELECT 1 FROM setlist s WHERE s.concert_id = c.id" in sql

    def test_does_not_reference_setlist_track(self):
        """대상 조회 SQL은 setlist_track 테이블을 참조하지 않아야 한다."""
        _, mock_session = self._run([])

        sql = str(mock_session.execute.call_args.args[0])
        assert "setlist_track" not in sql

    def test_keeps_fetch_attempted_backoff(self):
        """fetch_attempted_at 7일 재시도 간격 조건이 유지되어야 한다."""
        _, mock_session = self._run([])

        sql = str(mock_session.execute.call_args.args[0])
        assert "fetch_attempted_at IS NULL" in sql
        assert "INTERVAL '7 days'" in sql

    def test_returns_concert_dicts(self):
        """조회 결과를 concert dict 목록으로 변환해야 한다."""
        rows = [(3, "공연", date(2026, 9, 1), None, "mbid-1")]
        result, _ = self._run(rows)

        assert result == [
            {
                "concert_id": 3,
                "title": "공연",
                "start_date": "2026-09-01",
                "end_date": None,
                "artist_mbid": "mbid-1",
            }
        ]


class TestSaveSetlists:
    _ITEM = {"concert_id": 1, "setlist_fm_id": "4b4f4bb6"}

    def _run(self, setlists, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            save_setlists(setlists)

    def _executed_sql(self, mock_session):
        return " ".join(str(mock_session.execute.call_args_list[0].args[0]).split())

    def test_executes_once_per_item(self):
        """셋리스트 1건당 SQL이 정확히 1회 실행되어야 한다."""
        mock_session = MagicMock()
        self._run([self._ITEM], mock_session)

        assert mock_session.execute.call_count == 1

    def test_inserts_mapping_with_collected_at(self):
        """concert_id·setlist_fm_id·collected_at을 setlist 테이블에 INSERT해야 한다."""
        mock_session = MagicMock()
        self._run([self._ITEM], mock_session)

        sql = self._executed_sql(mock_session)
        assert (
            "INSERT INTO setlist (concert_id, setlist_fm_id, collected_at) "
            "VALUES (:concert_id, :setlist_fm_id, NOW())"
        ) in sql

    def test_on_conflict_updates_collected_at(self):
        """중복 setlist_fm_id 시 collected_at만 갱신해야 한다."""
        mock_session = MagicMock()
        self._run([self._ITEM], mock_session)

        sql = self._executed_sql(mock_session)
        assert "ON CONFLICT (setlist_fm_id) DO UPDATE SET collected_at = NOW()" in sql

    def test_params_contain_only_mapping_keys(self):
        """INSERT 파라미터는 concert_id·setlist_fm_id 두 키만 가져야 한다."""
        mock_session = MagicMock()
        self._run([self._ITEM], mock_session)

        params = mock_session.execute.call_args_list[0].args[1]
        assert params == {"concert_id": 1, "setlist_fm_id": "4b4f4bb6"}

    def test_does_not_touch_setlist_track(self):
        """저장 SQL은 setlist_track 테이블을 참조하지 않아야 한다."""
        mock_session = MagicMock()
        self._run([self._ITEM], mock_session)

        sqls = [str(c.args[0]) for c in mock_session.execute.call_args_list]
        assert not any("setlist_track" in sql for sql in sqls)

    def test_does_not_store_attribution_url(self):
        """저장 SQL은 attribution_url 컬럼을 포함하지 않아야 한다."""
        mock_session = MagicMock()
        self._run([self._ITEM], mock_session)

        assert "attribution_url" not in self._executed_sql(mock_session)

    def test_raise_on_error_propagates_failure(self):
        """raise_on_error=True면 SQLAlchemyError를 호출자에게 올려야 한다."""
        mock_session = MagicMock()
        mock_session.execute.side_effect = SQLAlchemyError("boom")
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            with pytest.raises(SQLAlchemyError):
                save_setlists([self._ITEM], raise_on_error=True)

    def test_logs_error_and_skips_on_failure(self, caplog):
        """raise_on_error=False면 저장 실패를 logger.error로 남기고 예외를 올리지 않아야 한다."""
        mock_session = MagicMock()
        mock_session.execute.side_effect = SQLAlchemyError("boom")

        with caplog.at_level(logging.ERROR, logger="db.repository"):
            self._run([self._ITEM], mock_session)

        assert any(r.levelno == logging.ERROR for r in caplog.records)

    def test_one_failure_does_not_stop_others(self):
        """한 건이 SQLAlchemyError로 실패해도 나머지 건은 계속 저장 시도되어야 한다."""
        mock_session = MagicMock()
        mock_session.execute.side_effect = [MagicMock(), SQLAlchemyError("boom"), MagicMock()]
        setlists = [
            {"concert_id": 1, "setlist_fm_id": "abc1"},
            {"concert_id": 2, "setlist_fm_id": "abc2"},
            {"concert_id": 3, "setlist_fm_id": "abc3"},
        ]

        self._run(setlists, mock_session)

        assert mock_session.execute.call_count == 3


class TestSaveConcertArtists:
    def _run(self, matches, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            save_concert_artists(matches)

    def test_inserts_into_concert_artist(self):
        """매칭 결과가 concert_artist 테이블에 INSERT되어야 한다."""
        mock_session = MagicMock()
        self._run(
            [{"concert_id": 1, "artist_id": 10}],
            mock_session,
        )

        insert_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "INSERT INTO concert_artist" in insert_sql

    def test_confidence_column_not_in_sql(self):
        """confidence 컬럼이 INSERT SQL에 포함되지 않아야 한다."""
        mock_session = MagicMock()
        self._run(
            [{"concert_id": 1, "artist_id": 10}],
            mock_session,
        )

        insert_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "confidence" not in insert_sql

    def test_on_conflict_do_nothing_in_sql(self):
        """중복 매칭 방지를 위해 ON CONFLICT DO NOTHING이 포함되어야 한다."""
        mock_session = MagicMock()
        self._run(
            [{"concert_id": 1, "artist_id": 10}],
            mock_session,
        )

        insert_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "ON CONFLICT" in insert_sql

    def test_inserts_multiple_matches(self):
        """복수 매칭 결과가 모두 INSERT되어야 한다."""
        mock_session = MagicMock()
        matches = [
            {"concert_id": 1, "artist_id": 10},
            {"concert_id": 2, "artist_id": 20},
        ]
        self._run(matches, mock_session)

        assert mock_session.execute.call_count == 2

    def test_handles_empty_list(self):
        """빈 리스트 입력 시 DB 호출 없이 종료되어야 한다."""
        mock_session = MagicMock()
        self._run([], mock_session)
        mock_session.execute.assert_not_called()

    def test_one_failure_does_not_stop_others(self):
        """한 건이 SQLAlchemyError로 실패해도 나머지 건은 계속 저장 시도되어야 한다."""
        mock_session = MagicMock()
        mock_session.execute.side_effect = [None, SQLAlchemyError("boom"), None]
        matches = [
            {"concert_id": 1, "artist_id": 10},
            {"concert_id": 2, "artist_id": 20},
            {"concert_id": 3, "artist_id": 30},
        ]

        self._run(matches, mock_session)

        assert mock_session.execute.call_count == 3


class TestSaveConcertArtistCandidates:
    def _run(self, matches, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            save_concert_artist_candidates(matches)

    def test_inserts_into_concert_artist_candidate(self):
        """매칭 결과가 concert_artist_candidate 테이블에 INSERT되어야 한다."""
        mock_session = MagicMock()
        self._run([{"concert_id": 1, "artist_id": 10}], mock_session)

        insert_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "INSERT INTO concert_artist_candidate" in insert_sql

    def test_one_failure_does_not_stop_others(self):
        """한 건이 SQLAlchemyError로 실패해도 나머지 건은 계속 저장 시도되어야 한다."""
        mock_session = MagicMock()
        mock_session.execute.side_effect = [SQLAlchemyError("boom"), None, None]
        matches = [
            {"concert_id": 1, "artist_id": 10},
            {"concert_id": 2, "artist_id": 20},
            {"concert_id": 3, "artist_id": 30},
        ]

        self._run(matches, mock_session)

        assert mock_session.execute.call_count == 3


class TestUpdateArtistIsComing:
    def _make_session_mock(self, rowcount=0):
        mock_session = MagicMock()
        mock_session.execute.return_value.rowcount = rowcount
        return mock_session

    def _run(self, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return update_artist_is_coming()

    def test_executes_update_statement(self):
        """artist 테이블에 UPDATE 쿼리가 실행되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        update_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "UPDATE artist" in update_sql

    def test_uses_kst_date_for_comparison(self):
        """공연 종료일 비교에 KST 기준 오늘 날짜가 사용되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        update_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "c.end_date >= (NOW() AT TIME ZONE 'Asia/Seoul')::date" in update_sql
        assert "CURRENT_DATE" not in update_sql

    def test_counts_only_upcoming_and_ongoing_concerts(self):
        """UPCOMING·ONGOING 공연만 is_coming 판단에 포함해야 한다 (Backend 예정 탭과 동일 기준)."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        update_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "c.status IN ('UPCOMING', 'ONGOING')" in update_sql

    def test_excludes_cancelled_concerts(self):
        """CANCELLED 공연만 있는 아티스트는 is_coming=false여야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        update_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "CANCELLED" not in update_sql
        assert "NOT IN" not in update_sql

    def test_sets_is_coming_field(self):
        """UPDATE 쿼리가 is_coming 필드를 갱신해야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        update_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "is_coming" in update_sql

    def test_only_updates_changed_rows(self):
        """값이 바뀌는 행만 UPDATE하도록 IS DISTINCT FROM 조건이 포함되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        update_sql = str(mock_session.execute.call_args_list[0].args[0])
        assert "IS DISTINCT FROM" in update_sql

    def test_returns_updated_row_count(self):
        """갱신된 행 수를 반환해야 한다."""
        mock_session = self._make_session_mock(rowcount=3)
        result = self._run(mock_session)

        assert result == 3


class TestUpdateConcertStatusByDate:
    def _run(self, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return update_concert_status_by_date()

    def _make_session_mock(self, rowcount=0):
        mock_session = MagicMock()
        mock_session.execute.return_value.rowcount = rowcount
        return mock_session

    def _executed_sql(self, mock_session):
        return str(mock_session.execute.call_args_list[0].args[0])

    def test_uses_kst_date_without_current_date(self):
        """오늘 날짜는 KST 표현식으로 계산하고 CURRENT_DATE를 쓰지 않아야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        sql = self._executed_sql(mock_session)
        assert "(NOW() AT TIME ZONE 'Asia/Seoul')::date" in sql
        assert "CURRENT_DATE" not in sql

    def test_case_includes_three_status_branches(self):
        """CASE가 종료일·시작일 비교와 ENDED·ONGOING·UPCOMING 분기를 포함해야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        sql = self._executed_sql(mock_session)
        assert "end_date <" in sql
        assert "start_date <=" in sql
        assert "'ENDED'" in sql
        assert "'ONGOING'" in sql
        assert "'UPCOMING'" in sql
        assert sql.index("THEN 'ENDED'") < sql.index("THEN 'ONGOING'")
        assert sql.index("THEN 'ONGOING'") < sql.index("ELSE 'UPCOMING'")

    def test_targets_only_upcoming_and_ongoing(self):
        """UPDATE 대상이 UPCOMING·ONGOING 상태로 한정되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        sql = self._executed_sql(mock_session)
        assert "UPDATE concert" in sql
        assert "status IN ('UPCOMING', 'ONGOING')" in sql

    def test_rechecks_status_in_outer_where(self):
        """실행 중 어드민이 취소한 공연을 덮어쓰지 않도록 바깥 WHERE에서도 상태를 확인해야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        assert "concert.status IN ('UPCOMING', 'ONGOING')" in self._executed_sql(mock_session)

    def test_updates_only_changed_rows(self):
        """상태 값이 바뀌는 행만 갱신하는 조건이 포함되어야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        assert "concert.status <> t.new_status" in self._executed_sql(mock_session)

    def test_executes_once(self):
        """session.execute를 한 번만 호출해야 한다."""
        mock_session = self._make_session_mock()
        self._run(mock_session)

        assert mock_session.execute.call_count == 1

    def test_returns_rowcount(self):
        """result.rowcount를 그대로 반환해야 한다."""
        mock_session = self._make_session_mock(rowcount=5)
        result = self._run(mock_session)

        assert result == 5

    def test_returns_zero_without_error(self):
        """rowcount=0이어도 예외 없이 0을 반환해야 한다."""
        mock_session = self._make_session_mock(rowcount=0)
        result = self._run(mock_session)

        assert result == 0


class TestSaveConcerts:
    _CONCERT = {
        "kopis_id": "PF100",
        "prfnm": "New Concert Title",
        "prfcast": "Cast",
        "prfpdfrom": "20240101",
        "prfpdto": "20240102",
        "fcltynm": "Venue",
        "updatedate": "20240101120000",
    }

    def _run(self, concerts, mock_session):
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return save_concerts(concerts)

    def test_skips_when_title_and_period_match_found(self):
        """title·기간 완전일치 시 저장을 건너뛰어야 한다 (회귀)."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = (5,)
        concert = {
            "kopis_id": "PF300",
            "prfnm": "Existing Title",
            "prfcast": "Cast",
            "prfpdfrom": "20240401",
            "prfpdto": "20240402",
            "fcltynm": "Venue",
            "updatedate": "20240401120000",
        }

        duplicates = self._run([concert], mock_session)

        assert duplicates == {"PF300"}
        assert mock_session.execute.call_count == 2
        sql, params = mock_session.execute.call_args_list[1].args
        assert "UPDATE concert" in str(sql)
        assert params == {"kopis_id": "PF300", "kopis_update_date": "20240401120000", "id": 5}

    def test_title_match_query_excludes_already_linked_rows(self):
        """title_match 쿼리는 kopis_id가 이미 채워진 행을 후보에서 제외해야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = (5,)
        concert = {
            "kopis_id": "PF300",
            "prfnm": "Existing Title",
            "prfcast": "Cast",
            "prfpdfrom": "20240401",
            "prfpdto": "20240402",
            "fcltynm": "Venue",
            "updatedate": "20240401120000",
        }

        self._run([concert], mock_session)

        sql, _ = mock_session.execute.call_args_list[0].args
        assert "kopis_id IS NULL" in str(sql)

    def test_update_query_only_touches_kopis_id_and_update_date(self):
        """매치 시 UPDATE는 kopis_id·kopis_update_date만 채우고 kopis_id IS NULL 조건을
        가져야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = (5,)
        concert = {
            "kopis_id": "PF300",
            "prfnm": "Existing Title",
            "prfcast": "Cast",
            "prfpdfrom": "20240401",
            "prfpdto": "20240402",
            "fcltynm": "Venue",
            "updatedate": "20240401120000",
        }

        self._run([concert], mock_session)

        sql, params = mock_session.execute.call_args_list[1].args
        assert "kopis_id IS NULL" in str(sql)
        assert set(params.keys()) == {"kopis_id", "kopis_update_date", "id"}

    def test_link_query_matches_title_and_period(self):
        """공연명·시작일·종료일이 모두 같은 공연만 연결 대상이어야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = (5,)

        self._run([dict(self._CONCERT)], mock_session)

        sql, params = mock_session.execute.call_args_list[0].args
        assert "title = :title" in str(sql)
        assert "start_date = :start_date" in str(sql)
        assert "end_date = :end_date" in str(sql)
        assert params == {
            "title": self._CONCERT["prfnm"],
            "start_date": self._CONCERT["prfpdfrom"],
            "end_date": self._CONCERT["prfpdto"],
        }

    def test_link_queries_exclude_excluded_and_cancelled(self):
        """연결 대상 조회와 UPDATE 모두 제외·취소 공연을 빼야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.return_value = (5,)

        self._run([dict(self._CONCERT)], mock_session)

        for call in mock_session.execute.call_args_list:
            assert "status NOT IN ('EXCLUDED', 'CANCELLED')" in str(call.args[0])

    def test_inserts_without_artist_lookup_when_title_differs(self):
        """공연명·기간이 같은 공연이 없으면 아티스트 조회 없이 바로 저장해야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchone.side_effect = [None, (10,)]
        concert = dict(self._CONCERT)

        duplicates = self._run([concert], mock_session)

        assert duplicates == set()
        assert concert["_new_concert_id"] == 10
        sqls = [str(c.args[0]) for c in mock_session.execute.call_args_list]
        assert len(sqls) == 2
        assert "concert_artist" not in sqls[0]
        assert "INSERT INTO concert" in sqls[1]

    def test_inserts_when_link_update_affects_no_row(self):
        """조회 직후 제외·취소돼 UPDATE가 0건이면 유실하지 않고 새로 저장해야 한다."""
        mock_session = MagicMock()
        mock_session.execute.return_value.rowcount = 0
        mock_session.execute.return_value.fetchone.side_effect = [(5,), (10,)]
        concert = dict(self._CONCERT)

        duplicates = self._run([concert], mock_session)

        assert duplicates == set()
        assert concert["_new_concert_id"] == 10


class TestGetDuplicateSuspects:
    def _run(self, rows):
        mock_session = MagicMock()
        mock_session.execute.return_value.fetchall.return_value = rows
        with patch("db.repository.get_session") as mock_get_session:
            mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
            mock_get_session.return_value.__exit__ = MagicMock(return_value=False)
            return get_duplicate_suspects(42, [7, 8]), mock_session

    def test_returns_empty_list_when_no_suspect(self):
        result, _ = self._run([])

        assert result == []

    def test_returns_all_suspects(self):
        result, _ = self._run(
            [
                (3, "공연 A", date(2027, 1, 1), date(2027, 1, 2)),
                (4, "공연 B", date(2027, 1, 2), date(2027, 1, 2)),
            ]
        )

        assert result == [
            {
                "concert_id": 3,
                "title": "공연 A",
                "start_date": "2027-01-01",
                "end_date": "2027-01-02",
            },
            {
                "concert_id": 4,
                "title": "공연 B",
                "start_date": "2027-01-02",
                "end_date": "2027-01-02",
            },
        ]

    def test_query_conditions(self):
        """자기 자신·KOPIS 연결·제외·취소 공연을 빼고, 경계일을 포함해 겹침을 봐야 한다."""
        _, mock_session = self._run([])

        sql, params = mock_session.execute.call_args.args
        sql = str(sql)
        assert "c.id <> n.id" in sql
        assert "c.kopis_id IS NULL" in sql
        assert "c.status NOT IN ('EXCLUDED', 'CANCELLED')" in sql
        assert "c.start_date <= n.end_date" in sql
        assert "c.end_date >= n.start_date" in sql
        assert "FROM concert_artist ca" in sql
        assert "ca.concert_id = c.id" in sql
        assert "ca.artist_id = ANY(:artist_ids)" in sql
        assert params == {"concert_id": 42, "artist_ids": [7, 8]}
