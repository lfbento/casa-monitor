"""Entrega do relatório — Telegram / WhatsApp (Evolution API) / E-mail (SMTP).

Canal selecionado por NOTIFY_CHANNEL no .env. Envio em blocos (Telegram limita
mensagens a 4096 chars).
"""
from __future__ import annotations

import json
import logging
import os
import smtplib
from email.mime.text import MIMEText
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

logger = logging.getLogger(__name__)

CHANNEL = os.getenv("NOTIFY_CHANNEL", "telegram")

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT = os.getenv("TELEGRAM_CHAT_ID", "")

# Botões clicáveis exigem consumidor de getUpdates — e o Telegram permite SÓ UM
# consumidor por token. O dono do token é o gateway do Hermes (DM do Bento):
# o long-poll de poll_callbacks derrubava o gateway ("Conflict: terminated by
# other getUpdates request") até ele desistir de vez. Só habilite
# TELEGRAM_CALLBACKS=1 se este token NÃO estiver em uso pelo gateway.
CALLBACKS_ENABLED = os.getenv("TELEGRAM_CALLBACKS", "0") == "1"
WA_URL = os.getenv("WHATSAPP_EVOLUTION_URL", "").rstrip("/")
WA_KEY = os.getenv("WHATSAPP_EVOLUTION_KEY", "")
WA_INSTANCE = os.getenv("WHATSAPP_EVOLUTION_INSTANCE", "")
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")
SMTP_TO = os.getenv("SMTP_TO", "")


def _chunks(text: str, size: int = 3900) -> list[str]:
    parts, buf = [], ""
    for line in text.splitlines(keepends=True):
        if len(buf) + len(line) > size:
            parts.append(buf)
            buf = ""
        buf += line
    if buf:
        parts.append(buf)
    return parts or [""]


def _http_client(timeout: float | None = None) -> httpx.Client:
    """Cliente HTTP com IPv4 forçado e timeout curto (ou o passado, p/ long-poll).

    O hang de ~60s nos uploads do Telegram era o httpx caindo no buraco
    negro de IPv6 (conexão pendurada até o timeout) — atrasando alertas em
    1 minuto inteiro. IPv4 + timeout curto + retry limitam o pior caso
    a poucos segundos.
    """
    return httpx.Client(
        timeout=httpx.Timeout(timeout or 12.0, connect=5.0),
        transport=httpx.HTTPTransport(local_address="0.0.0.0"),
    )


def send_telegram(text: str) -> bool:
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT):
        logger.error("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID não configurados")
        return False
    ok = True
    for part in _chunks(text):
        for attempt in (1, 2):
            try:
                with _http_client() as client:
                    resp = client.post(
                        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
                        json={"chat_id": TELEGRAM_CHAT, "text": part},
                    )
                ok = ok and resp.status_code == 200
                if resp.status_code != 200:
                    logger.error("Telegram HTTP %s: %s", resp.status_code, resp.text[:200])
                break
            except Exception as err:  # pylint: disable=broad-exception-caught
                logger.error("Telegram falhou (tentativa %d): %s", attempt, err)
                ok = False
    return ok


def send_photo(image_path: str, caption: str, buttons: list | None = None) -> bool:
    """Envia UMA foto com legenda (alerta de evento). Telegram: sendPhoto.

    buttons: linhas de botões clicáveis [(texto, callback_data), ...] —
    o toque chega em poll_callbacks (identificação em 1 toque)."""
    from pathlib import Path

    p = Path(image_path)
    if not p.exists():
        logger.error("foto não existe: %s", image_path)
        return send(caption)
    if CHANNEL == "telegram" and TELEGRAM_TOKEN and TELEGRAM_CHAT:
        if buttons and not CALLBACKS_ENABLED:
            logger.info("botões omitidos (TELEGRAM_CALLBACKS=0) — use o reply 'é #<id> <nome>'")
            buttons = None
        for attempt in (1, 2):
            try:
                data = {"chat_id": TELEGRAM_CHAT, "caption": caption[:1000]}
                if buttons:
                    data["reply_markup"] = json.dumps({
                        "inline_keyboard": [
                            [{"text": t, "callback_data": d} for t, d in row]
                            for row in buttons
                        ]
                    })
                with p.open("rb") as fh, _http_client() as client:
                    resp = client.post(
                        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto",
                        data=data,
                        files={"photo": (p.name, fh, "image/jpeg")},
                    )
                if resp.status_code == 200:
                    return True
                logger.error("sendPhoto HTTP %s: %s", resp.status_code, resp.text[:200])
            except Exception as err:  # pylint: disable=broad-exception-caught
                logger.error("sendPhoto falhou (tentativa %d): %s", attempt, err)
    # fallback: texto (com o caminho da foto)
    return send(f"{caption}\n\n📷 {image_path}")


def answer_callback(query_id: str, text: str = "") -> None:
    """Confirma o recebimento do toque (fecha o 'carregando' no botão)."""
    if not TELEGRAM_TOKEN:
        return
    try:
        with _http_client() as client:
            client.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/answerCallbackQuery",
                        json={"callback_query_id": query_id, "text": text})
    except Exception as err:  # pylint: disable=broad-exception-caught
        logger.error("answerCallbackQuery: %s", err)


def confirm_callback_message(chat_id: int, message_id: int, texto: str) -> None:
    """Remove os botões e marca a mensagem como respondida."""
    if not TELEGRAM_TOKEN:
        return
    try:
        with _http_client() as client:
            client.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/editMessageReplyMarkup",
                        json={"chat_id": chat_id, "message_id": message_id,
                              "reply_markup": {"inline_keyboard": []}})
            client.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/editMessageCaption",
                        json={"chat_id": chat_id, "message_id": message_id,
                              "caption": texto[:1000]})
    except Exception as err:  # pylint: disable=broad-exception-caught
        logger.error("editMessage: %s", err)


def poll_callbacks(handler) -> None:
    """Long-poll do getUpdates; dispatcha callback_query para handler(cq).

    Roda em thread daemon — os toques nos botões dos alertas caem aqui.
    Desativado por padrão: ver CALLBACKS_ENABLED (guerra de getUpdates)."""
    if not CALLBACKS_ENABLED:
        logger.info("callbacks desativados (TELEGRAM_CALLBACKS=0) — getUpdates pertence ao gateway do Hermes")
        return
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT):
        logger.info("callbacks desativados (sem token/chat)")
        return
    offset = 0
    while True:
        try:
            with _http_client(timeout=35.0) as client:
                resp = client.post(
                    f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates",
                    json={"offset": offset, "timeout": 30,
                          "allowed_updates": ["callback_query"]},
                )
            if resp.status_code != 200:
                continue
            for upd in resp.json().get("result", []):
                offset = upd["update_id"] + 1
                cq = upd.get("callback_query")
                if cq:
                    try:
                        handler(cq)
                    except Exception as err:  # pylint: disable=broad-exception-caught
                        logger.error("handler de callback: %s", err)
        except Exception:  # pylint: disable=broad-exception-caught
            pass


def send_whatsapp_evolution(text: str) -> bool:
    if not (WA_URL and WA_KEY and WA_INSTANCE):
        logger.error("WHATSAPP_EVOLUTION_* não configurados")
        return False
    try:
        resp = httpx.post(
            f"{WA_URL}/message/sendText/{WA_INSTANCE}",
            headers={"apikey": WA_KEY},
            json={"number": SMTP_TO or TELEGRAM_CHAT, "text": text},
            timeout=30,
        )
        return resp.status_code in (200, 201)
    except Exception as err:  # pylint: disable=broad-exception-caught
        logger.error("Evolution API falhou: %s", err)
        return False


def send_email(text: str) -> bool:
    if not (SMTP_HOST and SMTP_TO):
        logger.error("SMTP_HOST / SMTP_TO não configurados")
        return False
    try:
        msg = MIMEText(text, "plain", "utf-8")
        msg["Subject"] = "Relatório Diário de Segurança — casa"
        msg["From"] = SMTP_FROM or SMTP_USER
        msg["To"] = SMTP_TO
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.starttls()
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
        return True
    except Exception as err:  # pylint: disable=broad-exception-caught
        logger.error("E-mail falhou: %s", err)
        return False


def send(text: str) -> bool:
    """Dispara pelo canal configurado em NOTIFY_CHANNEL."""
    if CHANNEL == "telegram":
        return send_telegram(text)
    if CHANNEL == "whatsapp_evolution":
        return send_whatsapp_evolution(text)
    if CHANNEL == "email":
        return send_email(text)
    logger.info("NOTIFY_CHANNEL=none — relatório só salvo em disco")
    return True
