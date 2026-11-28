#!/usr/bin/env python3
"""Calibração usando PESSOA de altura conhecida (sem trena nos pontos).

A pessoa de pé em 2+ posições fornece, por posição: pixel do pé (chão) e
pixel do topo da cabeça. Isso resolve foco + pitch + yaw (+ altura da
câmera, se não medida) — e daí a homografia do chão sai do modelo.

Uso:
  calibrar_pessoa.py observacoes.json [--out calib.json]
  calibrar_pessoa.py --selftest

Formato de observacoes.json:
{
  "altura_pessoa_m": 1.70,
  "altura_camera_m": 3.15,          // opcional (se mediu; senão é estimada)
  "observacoes": [
    {"nome": "perto",   "topo": [u, v], "base": [u, v]},
    {"nome": "meio",    "topo": [u, v], "base": [u, v]},
    {"nome": "longe",   "topo": [u, v], "base": [u, v]},
    {"nome": "lateral", "topo": [u, v], "base": [u, v]}   // de preferência fora do eixo
  ]
}
"""
import json
import math
import sys

import numpy as np

from calibrar import projetar, rotacao, tabela_escala, erro_reprojecao


def resolver(obs, alt_pessoa, alt_cam=None, img_wh=(1280, 720)):
    """Mínimos quadrados: params = [f, pitch, yaw, cam_h?]; por obs, (Xi,Yi)."""
    from scipy.optimize import least_squares
    cx, cy = img_wh[0] / 2, img_wh[1] / 2
    fixar_alt = alt_cam is not None
    k = len(obs)

    def empacotar(f, pitch, yaw, alt, xys):
        p = [f, pitch, yaw] + ([] if fixar_alt else [alt])
        for x, y in xys:
            p += [x, y]
        return p

    def desempacotar(p):
        f, pitch, yaw = p[0], p[1], p[2]
        alt = alt_cam if fixar_alt else p[3]
        off = 3 if fixar_alt else 4
        xys = [(p[off + 2 * i], p[off + 2 * i + 1]) for i in range(k)]
        return f, pitch, yaw, alt, xys

    def resid(p):
        f, pitch, yaw, alt, xys = desempacotar(p)
        r = []
        for (ut, vt), (ub, vb), (X, Y) in zip(
                [o["topo"] for o in obs], [o["base"] for o in obs], xys):
            pb = projetar(f, pitch, yaw, alt, cx, cy, X, Y)          # pé: chão
            # topo da cabeça: mesmo (X,Y), altura alt_pessoa
            R = rotacao(pitch, yaw)
            Pc = R @ (np.array([X, Y, alt_pessoa]) - np.array([0, 0, alt]))
            if pb is None or Pc[2] <= 1e-6:
                r += [1e3, 1e3, 1e3, 1e3]
                continue
            pt = (cx + f * Pc[0] / Pc[2], cy + f * Pc[1] / Pc[2])
            r += [pb[0] - ub, pb[1] - vb, pt[0] - ut, pt[1] - vt]
        return r

    chute = empacotar(1200.0, math.radians(25), 0.0, 3.0,
                      [(6.0 * (i + 1), 0.0) for i in range(k)])
    lim_inf = [200, 0.05, -1.2] + ([] if fixar_alt else [1.5]) + [1, -30] * k
    lim_sup = [6000, 1.3, 1.2] + ([] if fixar_alt else [6.0]) + [40, 30] * k
    sol = least_squares(resid, chute, bounds=(lim_inf, lim_sup))
    f, pitch, yaw, alt, xys = desempacotar(sol.x)
    # Âncora de gauge: girar o mundo ao redor da câmera + yaw pelo mesmo
    # ângulo não muda os pixels (liberdade medida no selftest: resíduo 0
    # com yaw "errado"). Convenção: eixo x = câmera → 1ª posição (Y1 = 0);
    # o yaw reportado passa a ser relativo a esse eixo.
    delta = math.atan2(xys[0][1], xys[0][0])
    ca, sa = math.cos(-delta), math.sin(-delta)
    xys = [(x * ca - y * sa, x * sa + y * ca) for x, y in xys]
    yaw = yaw - delta
    return {"foco_px": round(float(f), 1),
            "pitch_graus": round(math.degrees(pitch), 2),
            "yaw_graus": round(math.degrees(yaw), 2),
            "altura_camera_m": round(float(alt), 2),
            "posicoes_estimadas_m": [[round(x, 2), round(y, 2)] for x, y in xys],
            "residuo_px": round(float(np.abs(sol.fun).max()), 2)}


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    dados = json.load(open(sys.argv[1]))
    alt_p = float(dados["altura_pessoa_m"])
    alt_c = dados.get("altura_camera_m")
    alt_c = float(alt_c) if alt_c else None
    obs = dados["observacoes"]
    if len(obs) < 2:
        print("ERRO: preciso de 2+ posições (3+ recomendado, uma fora do eixo)")
        return 1
    pose = resolver(obs, alt_p, alt_c)
    # com a pose resolvida, monta a homografia do chão pelo modelo
    from calibrar import homografia
    f, pitch = pose["foco_px"], math.radians(pose["pitch_graus"])
    yaw = math.radians(pose["yaw_graus"])
    alt = pose["altura_camera_m"]
    pontos = []
    for o, (X, Y) in zip(obs, pose["posicoes_estimadas_m"]):
        uv = projetar(f, pitch, yaw, alt, 640, 360, X, Y)
        pontos.append((uv[0], uv[1], X, Y))
    # acrescenta pontos sintéticos do modelo (pra homografia ficar bem
    # condicionada em todo o campo, não só onde ele pisou)
    for X in (2, 4, 7, 10, 14, 18):
        for Y in (-2, 2):
            uv = projetar(f, pitch, yaw, alt, 640, 360, float(X), float(Y))
            if uv:
                pontos.append((uv[0], uv[1], float(X), float(Y)))
    H = homografia(pontos)
    em, ex = erro_reprojecao(H, pontos[:len(obs)])
    resultado = {"modo": "pessoa", "altura_pessoa_m": alt_p, "pose": pose,
                 "homografia": H.tolist(), "erro_medio_m": round(em, 3),
                 "erro_max_m": round(ex, 3),
                 "escala_metros_para_pixel": tabela_escala(H)}
    destino = "calib.json"
    if "--out" in sys.argv:
        destino = sys.argv[sys.argv.index("--out") + 1]
    json.dump(resultado, open(destino, "w"), indent=2)
    print(f"calib.json gravado em {destino}")
    print(f"pose: {pose}")
    return 0


def selftest():
    # câmera conhecida: h=3.1m, pitch=27°, yaw=8°, f=1150px; pessoa 1.70
    alt, pitch, yaw, f = 3.1, math.radians(27), math.radians(8), 1150.0
    cx, cy = 640.0, 360.0
    alvo = [(4, 0), (9, 1.5), (14, -2), (7, -1)]
    obs = []
    for X, Y in alvo:
        base = projetar(f, pitch, yaw, alt, cx, cy, X, Y)
        R = rotacao(pitch, yaw)
        Pc = R @ (np.array([X, Y, 1.70]) - np.array([0, 0, alt]))
        topo = (cx + f * Pc[0] / Pc[2], cy + f * Pc[1] / Pc[2])
        obs.append({"topo": list(topo), "base": list(base)})
    pose = resolver(obs, 1.70, alt_cam=None)   # altura da câmera ESCONDIDA
    print(f"pose: {pose}")
    print("(esperado: foco~1150, pitch~27°, yaw~8°, alt~3.1m)")
    ok = (abs(pose["foco_px"] - 1150) < 25 and abs(pose["pitch_graus"] - 27) < 0.8
          and abs(pose["yaw_graus"] - 8) < 0.8 and abs(pose["altura_camera_m"] - 3.1) < 0.1)
    print("VEREDITO:", "✅ TUDO OK" if ok else "❌ FALHOU")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
