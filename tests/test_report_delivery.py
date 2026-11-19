from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta, timezone

import pytest

import main
from db.store import Store


def _report_file(tmp_path, date: str = "2026-11-13"):
    f = tmp_path / f"relatorio_{date}.md"
    f.write_text("# t\n## a\n## b\n## c\n## d")
    return f


def test_scheduled_report_logs_failure_not_success(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda store, now=None: _report_file(tmp_path))
    monkeypatch.setattr("notifier.send", lambda text: False)
    with caplog.at_level(logging.ERROR):
        main.run_scheduled_report(store=None)
    assert any("ENTREGA FALHOU" in r.message for r in caplog.records)
    assert not any("enviado" in r.message for r in caplog.records)


def test_scheduled_report_logs_success_when_delivered(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda store, now=None: _report_file(tmp_path))
    monkeypatch.setattr("notifier.send", lambda text: True)
    with caplog.at_level(logging.INFO):
        main.run_scheduled_report(store=None)
    assert any("enviado" in r.message for r in caplog.records)


def test_scheduled_report_records_delivered(monkeypatch, tmp_path, store: Store):
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path))
    monkeypatch.setattr("notifier.send", lambda text: True)
    main.run_scheduled_report(store)
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "delivered"
    assert rec["delivered_at"] is not None


def test_scheduled_report_records_delivery_failed(monkeypatch, tmp_path, store: Store):
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path))
    monkeypatch.setattr("notifier.send", lambda text: False)
    main.run_scheduled_report(store)
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "delivery_failed"
    assert rec["delivered_at"] is None


def test_scheduled_report_records_generation_failed(monkeypatch, store: Store):
    def boom(s, now=None):
        raise RuntimeError("LLM fora do ar")

    monkeypatch.setattr("report.daily_report.generate_report", boom)
    main.run_scheduled_report(store)
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    rec = store.report_delivery(today)
    assert rec["status"] == "generation_failed"
    assert "LLM fora do ar" in rec["error"]


def test_cli_returns_nonzero_on_send_failure(monkeypatch, tmp_path, store: Store):
    monkeypatch.setattr("db.store.Store", lambda: store)
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path))
    monkeypatch.setattr("notifier.send", lambda text: False)
    assert main.generate_report_now(send=True) == 1
    assert store.report_delivery("2026-11-13")["status"] == "delivery_failed"


def test_cli_returns_zero_without_send(monkeypatch, tmp_path, store: Store):
    monkeypatch.setattr("db.store.Store", lambda: store)
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path))
    assert main.generate_report_now(send=False) == 0
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "generated_not_sent"
    assert rec["delivered_at"] is None


def test_cli_records_generation_failed(monkeypatch, store: Store):
    monkeypatch.setattr("db.store.Store", lambda: store)

    def boom(s, now=None):
        raise RuntimeError("sem disco")

    monkeypatch.setattr("report.daily_report.generate_report", boom)
    assert main.generate_report_now(send=True) == 1
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    assert store.report_delivery(today)["status"] == "generation_failed"


def test_scheduled_failure_attempts_notice(monkeypatch, tmp_path, store: Store):
    calls = []
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path))

    def send(text):
        calls.append(text)
        return len(calls) > 1  # relatório recusa; aviso passa

    monkeypatch.setattr("notifier.send", send)
    main.run_scheduled_report(store)
    assert len(calls) == 2
    assert "falhou" in calls[1]
    assert store.report_delivery("2026-11-13")["status"] == "delivery_failed"


def test_notice_failure_keeps_record_and_log(monkeypatch, tmp_path, store: Store, caplog):
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path))

    def send(text):
        raise ConnectionError("canal fora do ar")

    monkeypatch.setattr("notifier.send", send)
    with caplog.at_level(logging.ERROR):
        main.run_scheduled_report(store)
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "delivery_failed"
    assert rec["delivered_at"] is None
    assert any("ENTREGA FALHOU" in r.message for r in caplog.records)


def test_generation_failure_attempts_notice(monkeypatch, store: Store):
    calls = []

    def boom(s, now=None):
        raise RuntimeError("LLM fora do ar")

    monkeypatch.setattr("report.daily_report.generate_report", boom)
    monkeypatch.setattr("notifier.send", lambda text: calls.append(text) or True)
    main.run_scheduled_report(store)
    assert len(calls) == 1
    assert "falhou" in calls[0]


def test_catchup_delivers_missing_yesterday(monkeypatch, tmp_path, store: Store):
    calls = []
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path, date=now.strftime("%Y-%m-%d")))
    monkeypatch.setattr("notifier.send", lambda text: calls.append(text) or True)
    main._catch_up_reports(store, now=datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc))
    assert store.report_delivery("2026-11-18")["status"] == "delivered"
    assert len(calls) == 1
    assert store.report_delivery("2026-11-19") is None  # antes das 22h: hoje não esperado


def test_catchup_skips_already_delivered(monkeypatch, tmp_path, store: Store):
    calls = []
    store.record_report_attempt("2026-11-18", "delivered", channel="telegram")
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: calls.append(now) or _report_file(tmp_path))
    monkeypatch.setattr("notifier.send", lambda text: calls.append(text) or True)
    main._catch_up_reports(store, now=datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc))
    assert calls == []


def test_catchup_includes_today_after_22h(monkeypatch, tmp_path, store: Store):
    seen = []

    def gen(s, now=None):
        seen.append(now.strftime("%Y-%m-%d"))
        return _report_file(tmp_path, date=now.strftime("%Y-%m-%d"))

    monkeypatch.setattr("report.daily_report.generate_report", gen)
    monkeypatch.setattr("notifier.send", lambda text: True)
    main._catch_up_reports(store, now=datetime(2026, 11, 19, 22, 30, tzinfo=timezone.utc))
    assert seen == ["2026-11-18", "2026-11-19"]
    assert store.report_delivery("2026-11-19")["status"] == "delivered"


def test_catchup_failure_is_recorded_not_delivered(monkeypatch, tmp_path, store: Store):
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: _report_file(tmp_path, date=now.strftime("%Y-%m-%d")))
    monkeypatch.setattr("notifier.send", lambda text: False)
    main._catch_up_reports(store, now=datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc))
    rec = store.report_delivery("2026-11-18")
    assert rec["status"] == "delivery_failed"
    assert rec["delivered_at"] is None


def test_catchup_generation_failure_recorded(monkeypatch, store: Store):
    def boom(s, now=None):
        raise RuntimeError("LLM fora do ar")

    monkeypatch.setattr("report.daily_report.generate_report", boom)
    main._catch_up_reports(store, now=datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc))
    assert store.report_delivery("2026-11-18")["status"] == "generation_failed"


def test_cli_date_flag_generates_past_window(monkeypatch, tmp_path, store: Store):
    monkeypatch.setattr("db.store.Store", lambda: store)
    seen = {}

    def gen(s, now=None):
        seen["now"] = now
        return _report_file(tmp_path, date=now.strftime("%Y-%m-%d"))

    monkeypatch.setattr("report.daily_report.generate_report", gen)
    monkeypatch.setattr(sys, "argv",
                        ["main.py", "--generate-report-now", "--date", "2026-11-13", "--no-send"])
    assert main.main() == 0
    assert seen["now"].strftime("%Y-%m-%d %H:%M") == "2026-11-13 22:00"
    assert (tmp_path / "relatorio_2026-11-13.md").exists()
    assert store.report_delivery("2026-11-13")["status"] == "generated_not_sent"


def test_cli_rejects_invalid_or_non_past_date(monkeypatch, store: Store):
    monkeypatch.setattr("db.store.Store", lambda: store)
    calls = []
    monkeypatch.setattr("report.daily_report.generate_report",
                        lambda s, now=None: calls.append(now))
    today = datetime.now().astimezone()
    for bad in ["2026-13-40", "lixo", today.strftime("%Y-%m-%d"),
                (today + timedelta(days=2)).strftime("%Y-%m-%d")]:
        monkeypatch.setattr(sys, "argv", ["main.py", "--generate-report-now", "--date", bad])
        assert main.main() == 1
    assert calls == []


def test_cli_date_requires_generate_flag(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "--date", "2026-11-13"])
    with pytest.raises(SystemExit) as exc:
        main.main()
    assert exc.value.code != 0