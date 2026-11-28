#!/usr/bin/env python3
"""Captura frames da câmera pra calibração (modo marcação/joinha).

Roda durante a calibração e grava frames completos em JPG (2 fps por
padrão) com o epoch no nome — depois eu segmento pelas suas marcas e
faço a média de pé/cabeça em cada posição.

Uso (do diretório ~/casa-monitor):
  .venv/bin/python calib/capturar.py --duracao 240 --fps 2
"""
import argparse
import asyncio
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from capture.ws_client import MilocoClient
from capture.decoder import H264StreamDecoder


async def capturar(duracao: float, fps_alvo: float, destino: Path) -> int:
    cliente = MilocoClient()
    await cliente.login()
    camera_id = await cliente.resolve_camera_id()
    dec = H264StreamDecoder()
    destino.mkdir(parents=True, exist_ok=True)
    intervalo = 1.0 / max(0.2, fps_alvo)
    ultimo_salvo = 0.0
    inicio = time.time()
    n = 0
    async for chunk in cliente.stream_h264(camera_id):
        for fr in dec.feed(chunk):
            if fr.arrival_wall - ultimo_salvo < intervalo:
                continue
            ultimo_salvo = fr.arrival_wall
            nome = destino / f"frame_{fr.arrival_wall:.3f}.jpg"
            cv2.imwrite(str(nome), fr.image, [cv2.IMWRITE_JPEG_QUALITY, 95])
            n += 1
            if n % 40 == 0:
                print(f"{n} frames ({time.time() - inicio:.0f}s)")
            if fr.arrival_wall - inicio >= duracao:
                print(f"FIM: {n} frames salvos em {destino}")
                return n
    print(f"FIM (stream encerrou): {n} frames em {destino}")
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duracao", type=float, default=240,
                    help="segundos de captura (padrão 240 = 4 min)")
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--out", default="calib/frames")
    args = ap.parse_args()
    asyncio.run(capturar(args.duracao, args.fps, Path(args.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
