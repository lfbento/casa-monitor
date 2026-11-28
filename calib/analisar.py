#!/usr/bin/env python3
"""Análise dos frames de calibração (modo marcação/joinha) — v2 pose.

Vieses corrigidos (medidos nos frames reais):
- braço do joinha inflava o bbox → mede pelo ESQUELETO (yolo11n-pose):
  tornozelos = pé; orelhas = altura útil (ear→ankle ≈ 0.91 × estatura);
- frames de caminhada contaminavam os clusters → segmenta por TEMPO
  parado (runs consecutivos com o pé estável).

Uso (de ~/casa-monitor): .venv/bin/python calib/analisar.py [dir] [altura_sapato_m]
"""
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from calibrar_pessoa import resolver

EAR_ANCLE = 0.88  # orelha(0.93×S) − tornozelo(0.05×S): span ≈ 0.88 × estatura


def main() -> int:
    dir_frames = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("calib/frames_calib1")
    estatura = float(sys.argv[2]) if len(sys.argv) > 2 else 1.70
    altura_efetiva = estatura * EAR_ANCLE
    arquivos = sorted(dir_frames.glob("frame_*.jpg"),
                      key=lambda p: float(p.stem.split("_")[1]))
    print(f"{len(arquivos)} frames | estatura {estatura}m "
          f"→ altura útil orelha-tornozelo {altura_efetiva:.2f}m")

    from ultralytics import YOLO
    modelo = YOLO("yolo11n-pose.pt")
    obs = []  # (epoch, ankle_x, ankle_y, ear_y)
    img_wh = None
    for arq in arquivos:
        img = cv2.imread(str(arq))
        if img is None:
            continue
        if img_wh is None:
            img_wh = (img.shape[1], img.shape[0])
            print(f"resolução: {img_wh[0]}x{img_wh[1]}")
        res = modelo.predict(img, conf=0.4, classes=[0], verbose=False)[0]
        if res.keypoints is None or len(res.keypoints) == 0:
            continue
        kps = res.keypoints.xy[0].cpu().tolist()          # 17 keypoints (x,y)
        confs = res.keypoints.conf[0].cpu().tolist() if res.keypoints.conf is not None else [1] * 17
        orelhas = [kps[i][1] for i in (3, 4) if confs[i] > 0.3]
        tornoz = [(kps[i][0], kps[i][1]) for i in (15, 16) if confs[i] > 0.3]
        if not orelhas or not tornoz:
            continue
        ax = float(np.mean([t[0] for t in tornoz]))
        ay = float(np.mean([t[1] for t in tornoz]))
        ey = float(np.mean(orelhas))
        obs.append((float(arq.stem.split("_")[1]), ax, ay, ey))

    print(f"{len(obs)} frames com esqueleto completo")
    if len(obs) < 15:
        print("ERRO: poucos frames")
        return 1

    # segmenta por tempo parado: runs com pé estável (≤8px) de ≥6 frames (3s)
    runs, atual = [], [obs[0]]
    for o in obs[1:]:
        ref = np.mean([[r[1], r[2]] for r in atual], axis=0)
        if abs(o[1] - ref[0]) <= 8 and abs(o[2] - ref[1]) <= 8:
            atual.append(o)
        else:
            if len(atual) >= 6:
                runs.append(atual)
            atual = [o]
    if len(atual) >= 6:
        runs.append(atual)
    runs.sort(key=len, reverse=True)
    print(f"{len(runs)} trechos parados; usando os 3 maiores")
    if len(runs) < 3:
        print("ERRO: menos de 3 posições paradas (joinha não apareceu?)")
        return 1

    posicoes = []
    for run in runs[:3]:
        ax = float(np.mean([o[1] for o in run]))
        ay = float(np.mean([o[2] for o in run]))
        ey = float(np.mean([o[3] for o in run]))
        std = float(np.std([o[2] for o in run]))
        posicoes.append({"nome": f"t{run[0][0]:.0f}", "topo": [ax, ey],
                         "base": [ax, ay], "frames": len(run),
                         "std_pe_px": round(std, 2)})
        print(f"  {len(run):3d} frames | pé=({ax:.0f},{ay:.0f}) orelha={ey:.0f} "
              f"altura_util={ay - ey:.0f}px std={std:.1f}")
        # salva o frame do MEIO do trecho pra inspeção visual
        meio = run[len(run) // 2][0]
        arq = dir_frames / f"frame_{meio:.3f}.jpg"
        if arq.exists():
            cv2.imwrite(f"calib/seg_{ay:.0f}.jpg", cv2.imread(str(arq)))

    # perto = pé mais embaixo (maior y) → marcas 3m, 5m, 8m
    posicoes.sort(key=lambda p: -p["base"][1])
    pose = resolver(posicoes, altura_efetiva, img_wh=img_wh)
    print(f"\npose: {pose}")
    print("\nvalidação contra as marcas:")
    for (x, y), marca in zip(pose["posicoes_estimadas_m"], [3.0, 5.0, 8.0]):
        d = math.hypot(x, y)
        print(f"  estimado {d:5.2f} m vs marca {marca:.1f} m "
              f"(erro {abs(d - marca):.2f} m)")
    json.dump({"estatura_m": estatura, "altura_efetiva_m": altura_efetiva,
               "observacoes": posicoes, "pose": pose},
              open("calib/analise.json", "w"), indent=2)
    print("\nsalvo em calib/analise.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
