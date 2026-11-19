#!/usr/bin/env python3
"""casa-monitor — CLI principal.

Uso:
  python main.py --capture-test [--seconds 20] [--save-every 5]
  python main.py --detect-test  [--seconds 60]     # YOLO + eventos sem VLM
  python main.py --run                            # daemon 24/7 + relatório 22h
  python main.py --generate-report-now            # gera e envia o relatório agora
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timedelta
import logging
import sys
import time

from PIL import Image

import settings
from capture.decoder import H264StreamDecoder
from capture.ws_client import MilocoClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s - %(message)s",
)
# httpx em INFO loga URLs de requisição (vazaria tokens de bot/API no console)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("casa-monitor")


async def capture_test(seconds: int, save_every: int) -> int:
    """Conecta no stream real, decodifica e salva frames de amostra."""
    settings.ensure_dirs()
    out_dir = settings.DATA_DIR / "capture_test"
    out_dir.mkdir(parents=True, exist_ok=True)

    client = MilocoClient()
    await client.login()
    camera_id = await client.resolve_camera_id()
    decoder = H264StreamDecoder()

    saved = decoded = 0
    t0 = time.monotonic()
    last_pts = 0.0
    log.info("Capturando por %ds da câmera %s ...", seconds, camera_id)

    async for chunk in client.stream_h264(camera_id):
        for frame in decoder.feed(chunk):
            decoded += 1
            last_pts = frame.pts
            if save_every and decoded % save_every == 0:
                path = out_dir / f"frame_{frame.seq:06d}.jpg"
                Image.fromarray(frame.image[:, :, ::-1]).save(path, quality=90)
                saved += 1
            if decoded == 1:
                h, w = frame.image.shape[:2]
                log.info("Primeiro frame: %dx%d", w, h)
        if time.monotonic() - t0 >= seconds:
            break

    elapsed = time.monotonic() - t0
    fps = decoded / elapsed if elapsed else 0
    log.info(
        "OK: %d frames decodificados em %.1fs (%.1f FPS), %d salvos em %s | último pts=%.2fs",
        decoded, elapsed, fps, saved, out_dir, last_pts,
    )
    return 0 if decoded > 0 else 2


def detect_test(seconds: int) -> int:
    """Roda YOLO + máquina de eventos por N segundos e resume."""
    from pipeline import MonitorPipeline

    pipe = MonitorPipeline()
    asyncio.run(pipe.run(duration_seconds=seconds))
    return 0


def generate_report_now(send: bool = True, now: datetime | None = None) -> int:
    from db.store import Store
    from notifier import CHANNEL, send as notify
    from report.daily_report import generate_report

    store = None
    try:
        settings.ensure_dirs()
        store = Store()
        path = generate_report(store, now=now)
    except Exception as err:  # pylint: disable=broad-exception-caught
        log.error("geração do relatório falhou: %s", err)
        date = (now or datetime.now().astimezone()).strftime("%Y-%m-%d")
        if store is not None:
            store.record_report_attempt(date, "generation_failed", error=str(err))
        return 1
    date = path.stem.removeprefix("relatorio_")
    text = path.read_text(encoding="utf-8")
    log.info("Relatório: %s (%d chars)", path, len(text))
    if not send:
        store.record_report_attempt(date, "generated_not_sent", path=str(path))
        return 0
    ok = notify(text)
    log.info("Envio: %s", "ok" if ok else "FALHOU (veja logs do notifier)")
    if ok:
        store.record_report_attempt(date, "delivered", path=str(path), channel=CHANNEL)
    else:
        store.record_report_attempt(date, "delivery_failed", path=str(path),
                                    error="canal recusou o envio")
    return 0 if ok else 1


def identify_person(event_id: int, name: str) -> int:
    """Registra a identidade da pessoa de um evento (quando o usuário responde)."""
    from pathlib import Path

    from db.store import Store
    from events.identity import crop_hist

    store = Store()
    ev = store.event_by_id(event_id)
    if not ev:
        log.error("evento #%d não encontrado", event_id)
        return 1
    crop_ref = ev.get("person_crop_path") or ev.get("snapshot_path")
    if not crop_ref or not Path(crop_ref).exists():
        log.error("evento #%d sem recorte/snapshot válido", event_id)
        return 1
    hist = crop_hist(Path(crop_ref))
    if hist is None:
        log.error("não consegui extrair a aparência do recorte")
        return 1
    from events.faceid import face_embed
    emb = face_embed(Path(crop_ref))
    desc = (ev.get("vlm_description") or "")[:200]
    pid = store.add_known_person(name, desc, crop_ref, hist.tobytes(),
                                 source_event_id=event_id,
                                 signature_source="person_crop",
                                 face_emb=emb.tobytes() if emb is not None else None)
    store.set_event_person_label(event_id, name)
    log.info("pessoa registrada: #%d %s (evento #%d) [%s] — eventos futuros sairão identificados",
             pid, name, event_id,
             "rosto ✓ ArcFace" if emb is not None else "sem rosto — só histograma")
    return 0


def list_people() -> int:
    from db.store import Store

    people = Store().known_people()
    if not people:
        print("nenhuma pessoa registrada ainda")
        return 0
    for p in people:
        print(f"#{p['id']} {p['name']} — {p['description'] or '(sem descrição)'} "
              f"[evento origem #{p['source_event_id']}]")
    return 0


def _notify_report_failure(detail: str) -> None:
    """Aviso best-effort no canal do usuário; nunca mascara a falha original."""
    from notifier import send as notify

    try:
        ok = notify(f"⚠️ casa-monitor: o relatório diário falhou ({detail}). "
                    "Veja journalctl --user -u casa-monitor.")
        if not ok:
            log.error("aviso de falha do relatório não foi entregue pelo canal")
    except Exception:  # pylint: disable=broad-exception-caught
        log.exception("aviso de falha do relatório também falhou")


def run_scheduled_report(store) -> None:
    """Gera e envia o relatório agendado, registrando a entrega real."""
    from notifier import CHANNEL, send as notify
    from report.daily_report import generate_report

    date = datetime.now().astimezone().strftime("%Y-%m-%d")
    try:
        path = generate_report(store)
    except Exception as err:  # pylint: disable=broad-exception-caught
        log.error("relatório 22h falhou: %s", err)
        if store is not None:
            store.record_report_attempt(date, "generation_failed", error=str(err))
        _notify_report_failure(f"geração: {err}")
        return
    date = path.stem.removeprefix("relatorio_")
    try:
        ok = notify(path.read_text(encoding="utf-8"))
        error = None
    except Exception as err:  # pylint: disable=broad-exception-caught
        log.error("relatório 22h falhou: %s", err)
        ok, error = False, str(err)
    if ok:
        if store is not None:
            store.record_report_attempt(date, "delivered", path=str(path), channel=CHANNEL)
        log.info("relatório 22h enviado: %s", path)
    else:
        if store is not None:
            store.record_report_attempt(date, "delivery_failed", path=str(path),
                                        error=error or "canal recusou o envio")
        log.error("relatório 22h gerado mas a ENTREGA FALHOU: %s", path)
        _notify_report_failure(f"entrega: {error or 'canal recusou o envio'}")


def _catch_up_reports(store, now: datetime | None = None) -> None:
    """Recupera relatórios esperados não entregues: ontem e hoje (se já passou das 22h)."""
    from notifier import CHANNEL, send as notify
    from report.daily_report import generate_report

    now = now or datetime.now().astimezone()
    expected = [(now - timedelta(days=1)).date()]
    if now.hour >= 22:
        expected.append(now.date())
    for day in expected:
        date = day.isoformat()
        rec = store.report_delivery(date)
        if rec is not None and rec["status"] == "delivered":
            continue
        ref = datetime(day.year, day.month, day.day, 22, 0, tzinfo=now.tzinfo)
        try:
            path = generate_report(store, now=ref)
        except Exception as err:  # pylint: disable=broad-exception-caught
            log.error("catch-up do relatório %s falhou: %s", date, err)
            store.record_report_attempt(date, "generation_failed", error=str(err))
            continue
        try:
            ok = notify(path.read_text(encoding="utf-8"))
            error = None
        except Exception as err:  # pylint: disable=broad-exception-caught
            log.error("catch-up do relatório %s falhou: %s", date, err)
            ok, error = False, str(err)
        if ok:
            store.record_report_attempt(date, "delivered", path=str(path), channel=CHANNEL)
            log.info("catch-up: relatório %s enviado: %s", date, path)
        else:
            store.record_report_attempt(date, "delivery_failed", path=str(path),
                                        error=error or "canal recusou o envio")
            log.error("catch-up: relatório %s gerado mas a ENTREGA FALHOU", date)


def run_daemon() -> int:
    """Daemon 24/7: pipeline contínuo + relatório às 22h00 + manutenção 23h00."""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from pipeline import MonitorPipeline

    async def _main() -> None:
        pipe = MonitorPipeline()
        scheduler = AsyncIOScheduler(timezone="America/Sao_Paulo")

        def daily_report() -> None:
            run_scheduled_report(pipe.store)

        scheduler.add_job(daily_report, "cron", hour=22, minute=0, id="relatorio_22h")
        scheduler.add_job(pipe.maintenance, "cron", hour=23, minute=0, id="manutencao")
        scheduler.add_job(lambda: _catch_up_reports(pipe.store), "date",
                          run_date=datetime.now().astimezone() + timedelta(seconds=5),
                          id="catch_up_relatorios")
        scheduler.start()
        log.info("agendador ativo: relatório 22h00 + manutenção 23h00 + catch-up na subida (America/Sao_Paulo)")
        await pipe.run()

    asyncio.run(_main())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitoramento inteligente + relatório diário 22h")
    parser.add_argument("--capture-test", action="store_true", help="testa a captura real da câmera")
    parser.add_argument("--detect-test", action="store_true", help="roda YOLO+eventos por N segundos")
    parser.add_argument("--seconds", type=int, default=20, help="duração dos testes (s)")
    parser.add_argument("--save-every", type=int, default=25, help="salva 1 JPEG a cada N frames (0=não salva)")
    parser.add_argument("--generate-report-now", action="store_true", help="gera e envia o relatório agora")
    parser.add_argument("--no-send", action="store_true", help="com --generate-report-now: só gera, não envia")
    parser.add_argument("--date", metavar="YYYY-MM-DD",
                        help="com --generate-report-now: relatório de data passada (janela até 22h da data)")
    parser.add_argument("--identify-person", nargs=2, metavar=("EVENTO_ID", "NOME"),
                        help="registra a identidade da pessoa de um evento")
    parser.add_argument("--list-people", action="store_true", help="lista pessoas registradas")
    parser.add_argument("--run", action="store_true", help="roda o daemon 24/7")
    args = parser.parse_args()

    if args.capture_test:
        return asyncio.run(capture_test(args.seconds, args.save_every))
    if args.detect_test:
        return detect_test(args.seconds)
    if args.date and not args.generate_report_now:
        parser.error("--date requer --generate-report-now")
    if args.generate_report_now:
        now = None
        if args.date:
            try:
                day = datetime.strptime(args.date, "%Y-%m-%d").date()
            except ValueError:
                log.error("--date inválida: %s (use YYYY-MM-DD)", args.date)
                return 1
            if day >= datetime.now().astimezone().date():
                log.error("--date deve ser data passada: %s (para hoje, use --generate-report-now sem --date)",
                          args.date)
                return 1
            local_tz = datetime.now().astimezone().tzinfo
            now = datetime(day.year, day.month, day.day, 22, 0, tzinfo=local_tz)
        return generate_report_now(send=not args.no_send, now=now)
    if args.identify_person:
        return identify_person(int(args.identify_person[0]), args.identify_person[1])
    if args.list_people:
        return list_people()
    if args.run:
        return run_daemon()

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
