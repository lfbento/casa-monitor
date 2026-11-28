#!/usr/bin/env python3
"""Calibração pixels→metros do casa-monitor (plano do chão).

Uso:
  calibrar.py pontos.json [--out calib.json]
  calibrar.py --selftest

Formato de pontos.json:
{
  "altura_camera_m": 3.15,
  "pontos": [
    {"nome": "caixa1", "pixel": [640, 512], "chao_m": {"x": 2.0, "y": 0.0}},
    ...
  ]
}
chao_m: origem = ponto do chão ABAIXO da câmera (nadir);
        x = distância pra frente (eixo da câmera), y = lateral (esq+/dir-).
OBS: use o ponto de CONTATO do objeto com o chão, não o centro da caixa.
"""
import json
import math
import sys

import numpy as np


# ---------- homografia do plano do chão (DLT) ----------
def homografia(pontos):
    """pontos: [(u, v, X, Y), ...] >= 4, não colineares. Retorna H 3x3."""
    if len(pontos) < 4:
        raise ValueError("precisa de pelo menos 4 pontos")
    us = np.array([[u, v] for u, v, _, _ in pontos], float)
    xs = np.array([[X, Y] for _, _, X, Y in pontos], float)
    # normalização (condicionamento do DLT)
    def _norm(pts):
        c = pts.mean(0)
        s = np.sqrt(2) / np.abs(pts - c).mean()
        T = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]])
        return T, np.hstack([pts, np.ones((len(pts), 1))]) @ T.T
    Tu, pu = _norm(us)
    Tx, px = _norm(xs)
    A = []
    for (u, v, _), (X, Y, _) in zip(pu, px):
        A.append([-X, -Y, -1, 0, 0, 0, u * X, u * Y, u])
        A.append([0, 0, 0, -X, -Y, -1, v * X, v * Y, v])
    _, _, Vt = np.linalg.svd(np.array(A))
    Hn = Vt[-1].reshape(3, 3)
    Hg2p = np.linalg.inv(Tu) @ Hn @ Tx      # chão → pixel (o DLT resolve assim)
    H = np.linalg.inv(Hg2p)                 # queremos pixel → chão
    return H / H[2, 2]


def aplicar(H, u, v):
    p = H @ np.array([u, v, 1.0])
    return p[0] / p[2], p[1] / p[2]


def erro_reprojecao(H, pontos):
    """Erro médio em METROS no chão (distância entre ponto medido e projetado)."""
    errs = []
    for u, v, X, Y in pontos:
        gx, gy = aplicar(H, u, v)
        errs.append(math.hypot(gx - X, gy - Y))
    return float(np.mean(errs)), float(np.max(errs))


# ---------- modelo direto da câmera (para estimar ângulos) ----------
def rotacao(pitch, yaw):
    """Mundo→câmera. Mundo: x=frente, y=esquerda, z=cima; câmera em (0,0,alt).
    Convenção OpenCV da câmera: x=direita, y=baixo, z=frente.
    pitch>0 = olhando pra baixo; yaw>0 = girada pra esquerda."""
    cp, sp = math.cos(pitch), math.sin(pitch)
    cs, ss = math.cos(yaw), math.sin(yaw)
    right = np.array([ss, -cs, 0.0])            # eixo x da câmera no mundo
    down = np.array([-sp * cs, -sp * ss, -cp])  # eixo y (pra baixo)
    fwd = np.array([cp * cs, cp * ss, -sp])     # eixo z (frente)
    return np.vstack([right, down, fwd])


def projetar(f, pitch, yaw, alt, cx, cy, X, Y):
    """Projeta ponto do chão (X,Y,0) na imagem. Câmera em (0,0,alt)."""
    R = rotacao(pitch, yaw)
    P = np.array([X, Y, 0.0]) - np.array([0, 0, alt])
    xc, yc, zc = R @ P          # P_c = R @ (P - C)
    if zc <= 1e-6:
        return None
    return cx + f * xc / zc, cy + f * yc / zc


def estimar_pose(pontos, alt, img_wh=(1280, 720)):
    """Estima (f, pitch, yaw) por mínimos quadrados (scipy se houver)."""
    try:
        from scipy.optimize import least_squares
    except ImportError:
        return None
    cx, cy = img_wh[0] / 2, img_wh[1] / 2

    def resid(params):
        f, pitch, yaw = params
        r = []
        for u, v, X, Y in pontos:
            p = projetar(f, pitch, yaw, alt, cx, cy, X, Y)
            if p is None:
                r += [1e3, 1e3]
            else:
                r += [p[0] - u, p[1] - v]
        return r

    chute = [1200.0, math.radians(25), 0.0]
    sol = least_squares(resid, chute, bounds=([200, 0.05, -1.2], [6000, 1.3, 1.2]))
    f, pitch, yaw = sol.x
    return {"foco_px": round(float(f), 1),
            "pitch_graus": round(math.degrees(pitch), 2),
            "yaw_graus": round(math.degrees(yaw), 2)}


# ---------- utilidades ----------
def tabela_escala(H, distancias=(2, 4, 6, 8, 12, 16, 20)):
    """metros→pixel ao longo do eixo x (frente): onde cai cada distância."""
    out = {}
    for d in distancias:
        p = np.linalg.inv(H) @ np.array([float(d), 0.0, 1.0])
        u, v = p[0] / p[2], p[1] / p[2]
        out[d] = {"pixel": [round(u, 1), round(v, 1)]}
    return out


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    dados = json.load(open(sys.argv[1]))
    alt = float(dados["altura_camera_m"])
    pontos = [(p["pixel"][0], p["pixel"][1],
               p["chao_m"]["x"], p["chao_m"]["y"]) for p in dados["pontos"]]
    if len(pontos) < 4:
        print("ERRO: preciso de 4+ pontos (não colineares)")
        return 1
    H = homografia(pontos)
    erro_med, erro_max = erro_reprojecao(H, pontos)
    pose = estimar_pose(pontos, alt) or {"aviso": "scipy indisponível — sem ângulos"}
    resultado = {
        "altura_camera_m": alt,
        "homografia": H.tolist(),
        "erro_medio_m": round(erro_med, 3),
        "erro_max_m": round(erro_max, 3),
        "pose": pose,
        "escala_metros_para_pixel": tabela_escala(H),
    }
    destino = "calib.json"
    if "--out" in sys.argv:
        destino = sys.argv[sys.argv.index("--out") + 1]
    json.dump(resultado, open(destino, "w"), indent=2)
    print(f"calib.json gravado em {destino}")
    print(f"erro de reprojeção: média {erro_med:.3f}m / máx {erro_max:.3f}m")
    print(f"pose estimada: {pose}")
    return 0


# ---------- selftest (câmera sintética de verdade) ----------
def selftest():
    # câmera conhecida: h=3m, pitch=25°, yaw=10°, f=1200px
    alt, pitch, yaw, f = 3.0, math.radians(25), math.radians(10), 1200.0
    cx, cy = 640.0, 360.0
    alvo = [(3, 1), (5, -1.5), (8, 2), (11, -2), (14, 0.5), (17, -0.5)]
    pontos = []
    for X, Y in alvo:
        uv = projetar(f, pitch, yaw, alt, cx, cy, X, Y)
        assert uv, "ponto atrás da câmera?"
        pontos.append((uv[0], uv[1], float(X), float(Y)))
    H = homografia(pontos[:4])
    em, ex = erro_reprojecao(H, pontos)   # avalia nos 6 (4 treino + 2 cegos)
    pose = estimar_pose(pontos, alt)
    print(f"selftest: erro médio={em:.4f}m máx={ex:.4f}m (4 de calibração + 2 cegos)")
    print(f"pose: {pose}  (esperado: foco~1200, pitch~25°, yaw~10°)")
    # checagem física independente: o ponto do chão a d=h/tan(pitch) NO EIXO
    # da câmera deve cair exatamente na linha central da imagem (v ≈ cy)
    d_eixo = alt / math.tan(pitch)
    uv = projetar(f, pitch, yaw, alt, cx, cy,
                  d_eixo * math.cos(yaw), d_eixo * math.sin(yaw))
    ok_fisica = uv is not None and abs(uv[1] - cy) < 2.0
    ok_erro = em < 0.05
    ok_pose = (pose and abs(pose["pitch_graus"] - 25) < 1.0
               and abs(pose["yaw_graus"] - 10) < 1.0 and abs(pose["foco_px"] - 1200) < 30)
    print(f"física independente (d=h/tan(pitch) → linha central): "
          f"{'ok' if ok_fisica else 'FALHOU'} "
          f"(v={uv[1] if uv else float('nan'):.1f}, esperado {cy})")
    print("VEREDITO:", "✅ TUDO OK" if (ok_erro and ok_pose and ok_fisica) else "❌ FALHOU")
    return 0 if (ok_erro and ok_pose and ok_fisica) else 1


if __name__ == "__main__":
    raise SystemExit(main())
