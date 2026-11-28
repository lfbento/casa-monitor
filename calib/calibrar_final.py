#!/usr/bin/env python3
"""Calibração final: ajusta f + k1 (distorção radial) + pose com as marcas
medidas como âncora (X fixo = marca + 0,3 m; Y livre por posição).

Motivo: medido nos frames reais de 2026-11-28 — o foco efetivo variava
com a distância (765 px perto × 1268 px longe) = assinatura de barrel
distortion de lente grande-angular. O modelo de pino simples não serve.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from calibrar import rotacao

MARCAS = [3.3, 5.3, 8.3]   # metros do plano da parede/lente (medido pelo usuário)
ALT_CAM = 5.0              # altura da câmera até o chão (MEDIDA pelo usuário)
ESTATURA = 1.70
ALT_UTIL = 0.88 * ESTATURA  # orelha→tornozelo
IMG_WH = (1920, 1080)


def projetar_dist(f, k1, pitch, yaw, alt, cx, cy, X, Y, Z=0.0):
    R = rotacao(pitch, yaw)
    Pc = R @ (np.array([X, Y, Z]) - np.array([0, 0, alt]))
    if Pc[2] <= 1e-6:
        return None
    xn, yn = Pc[0] / Pc[2], Pc[1] / Pc[2]
    r2 = xn * xn + yn * yn
    d = 1.0 + k1 * r2
    return cx + f * xn * d, cy + f * yn * d


def ajustar(obs):
    from scipy.optimize import least_squares
    cx, cy = IMG_WH[0] / 2, IMG_WH[1] / 2

    def resid(p):
        f, k1, pitch, yaw = p[:4]
        alt = ALT_CAM          # altura conhecida (medida) — não é mais incógnita
        ys = p[4:]
        r = []
        for i, o in enumerate(obs):
            X, Y = MARCAS[i], ys[i]
            pb = projetar_dist(f, k1, pitch, yaw, alt, cx, cy, X, Y, 0.0)
            pt = projetar_dist(f, k1, pitch, yaw, alt, cx, cy, X, Y, ALT_UTIL)
            if pb is None or pt is None:
                r += [500, 500, 500, 500]
                continue
            r += [pb[0] - o["base"][0], pb[1] - o["base"][1],
                  pt[0] - o["topo"][0], pt[1] - o["topo"][1]]
        return r

    lo = [300, -1.0, 0.05, -1.0, -6, -6, -6]
    hi = [4000, 1.0, 1.3, 1.0, 6, 6, 6]
    # multi-start: o landscape tem mínimos locais (medido — starts ingênuos
    # saturavam os limites com resíduo ~100px). Varre inicializações plausíveis.
    melhor, melhor_sol = float("inf"), None
    for f0 in (800.0, 1200.0, 1600.0):
        for pitch0 in (15.0, 25.0, 35.0):
            for yaw0 in (-10.0, 0.0, 10.0):
                p0 = [f0, 0.0, math.radians(pitch0), math.radians(yaw0),
                      0.0, 0.0, 0.0]
                try:
                    sol = least_squares(resid, p0, bounds=(lo, hi))
                except Exception:
                    continue
                custo = float(np.abs(sol.fun).max())
                if custo < melhor:
                    melhor, melhor_sol = custo, sol
    sol = melhor_sol
    f, k1, pitch, yaw = sol.x[:4]
    alt = ALT_CAM
    return {"foco_px": round(float(f), 1), "k1": round(float(k1), 4),
            "pitch_graus": round(math.degrees(pitch), 2),
            "yaw_graus": round(math.degrees(yaw), 2),
            "altura_camera_m": round(float(alt), 2),
            "laterais_m": [round(float(y), 2) for y in sol.x[5:]],
            "residuo_max_px": round(float(np.abs(sol.fun).max()), 2)}


def main():
    dados = json.load(open(sys.argv[1]))  # calib/analise.json
    obs = dados["observacoes"]
    # ordem: perto → longe (pé mais embaixo primeiro)
    obs = sorted(obs, key=lambda o: -o["base"][1])[:3]
    print("posições (pé → marcas):")
    for o, d in zip(obs, MARCAS):
        print(f"  pé=({o['base'][0]:.0f},{o['base'][1]:.0f}) "
              f"altura_util={o['base'][1] - o['topo'][1]:.0f}px → {d}m")
    pose = ajustar(obs)
    print(f"\npose: {pose}")
    # sanidade física: h/tan(pitch) ≈ distância onde o eixo corta o chão
    d_eixo = pose["altura_camera_m"] / math.tan(math.radians(pose["pitch_graus"]))
    print(f"sanidade: o eixo da câmera corta o chão a {d_eixo:.1f} m")
    json.dump({"modo": "pessoa+marcas+k1", "marcas_m": MARCAS,
               "estatura_m": ESTATURA, "pose": pose},
              open("calib/calib_final.json", "w"), indent=2)
    print("salvo em calib/calib_final.json")


if __name__ == "__main__":
    main()
