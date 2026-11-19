from __future__ import annotations

import pytest

from db.store import Store


def test_unknown_date_has_no_record(store: Store) -> None:
    assert store.report_delivery("2026-11-13") is None


def test_delivered_record_carries_confirmation(store: Store) -> None:
    store.record_report_attempt("2026-11-13", "delivered",
                                path="reports/relatorio_2026-11-13.md", channel="telegram")
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "delivered"
    assert rec["delivered_at"] is not None
    assert rec["channel"] == "telegram"
    assert rec["generated_at"] is not None


def test_last_attempt_wins_and_failure_clears_delivery(store: Store) -> None:
    store.record_report_attempt("2026-11-13", "delivered", channel="telegram")
    store.record_report_attempt("2026-11-13", "delivery_failed", error="canal recusou")
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "delivery_failed"
    assert rec["delivered_at"] is None
    assert rec["channel"] is None
    assert rec["error"] == "canal recusou"


def test_generated_not_sent_is_not_delivered(store: Store) -> None:
    store.record_report_attempt("2026-11-13", "generated_not_sent",
                                path="reports/relatorio_2026-11-13.md")
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "generated_not_sent"
    assert rec["delivered_at"] is None


def test_generation_failed_has_no_generated_at(store: Store) -> None:
    store.record_report_attempt("2026-11-13", "generation_failed", error="LLM indisponível")
    rec = store.report_delivery("2026-11-13")
    assert rec["status"] == "generation_failed"
    assert rec["generated_at"] is None
    assert rec["delivered_at"] is None


def test_invalid_status_is_rejected(store: Store) -> None:
    with pytest.raises(AssertionError):
        store.record_report_attempt("2026-11-13", "enviado")


def test_record_survives_reopen(tmp_path) -> None:
    path = tmp_path / "monitoring.db"
    first = Store(path)
    first.record_report_attempt("2026-11-13", "delivered", channel="telegram")
    first.close()

    second = Store(path)
    try:
        assert second.report_delivery("2026-11-13")["status"] == "delivered"
    finally:
        second.close()