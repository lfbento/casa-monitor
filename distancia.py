#!/usr/bin/env python3
"""Distância e altura estimada — calibração EMPÍRICA (3 pontos confirmados).

Âncoras (medidas pelo usuário + confirmadas em campo, 2026-11-28):
  bbox y2 (pé) → distância:   840 → 3,3 m | 650 → 4,8 m | 474 → 8,3 m
  span bbox de 1,70 m:        493px @3,3 | 426px @4,8 | 283px @8,3

Curvas racionais (3 pontos, 3 parâmetros) = passam EXATAS pelas âncoras.
Nada de modelo de pino: câmera grande-angular + terreno real mandam.

Usado pelo pipeline na legenda do alerta (base = bbox do YOLO).
"""
from typing import Optional

# d(v) = (A·v + B)/(v + C)  — ajustada nas 3 âncoras
_A, _B, _C = 0.008211, 1996.07, -233.04

# span(d) = (P·d + Q)/(d + R) — span esperado de pessoa de 1,70 m
# (referências com braço erguido do joinha → gente "normal" lê ~10% menor;
#  por isso o aviso "±15cm" na saída)
_P, _Q, _R = -1968.6, 32921.2, 50.3

ESTATURA_REF = 1.70


def distancia_pe(v_px) -> Optional[float]:
    """Distância (m) do ponto do chão sob o pé do bbox (y2). None = fora da faixa."""
    try:
        v = float(v_px)
    except (TypeError, ValueError):
        return None
    den = v + _C
    if abs(den) < 1e-6:
        return None
    d = (_A * v + _B) / den
    if not (0.5 <= d <= 40.0):
        return None
    return round(d, 1)


def altura_estimada(y1_px, y2_px, distancia_m) -> Optional[float]:
    """Altura estimada (m) da pessoa pelo span do bbox e a distância."""
    try:
        span = float(y2_px) - float(y1_px)
        d = float(distancia_m)
    except (TypeError, ValueError):
        return None
    if span <= 10 or d <= 0:
        return None
    ref = (_P * d + _Q) / (d + _R)
    if ref <= 1:
        return None
    h = ESTATURA_REF * span / ref
    if not (0.5 <= h <= 2.4):
        return None
    return round(h, 2)


if __name__ == "__main__":
    print("— distância (âncoras):")
    for v, esperado in ((840, 3.3), (650, 4.8), (474, 8.3)):
        d = distancia_pe(v)
        ok = "✅" if abs(d - esperado) < 0.05 else "❌"
        print(f"  {ok} y2={v} → {d} m (esperado {esperado} m)")
    print("— altura (âncoras, 1,70 m):")
    for y1, y2, d in ((347, 840, 3.3), (224, 650, 4.8), (191, 474, 8.3)):
        h = altura_estimada(y1, y2, d)
        ok = "✅" if h and abs(h - 1.70) < 0.05 else "❌"
        print(f"  {ok} span={y2 - y1}px @{d}m → {h} m")
