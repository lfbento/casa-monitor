# Calibração de distância do casa-monitor — procedimento

Objetivo: mapear pixels → metros (plano do chão) pra medir distância real
das pessoas nos alertas + estimar pitch/yaw da câmera.

## Você faz (em casa, ~10 min)

### Modo A — marcação + joinha (o seu rito) ⭐

1. **Marque 3 pontos no chão** com trena: **3 m, 5 m e 8 m** (de preferência
   um deles **um pouco pro lado**, não todos em linha reta). De bônus, essas
   marcas viram **validação**: a distância que a calibração estimar precisa
   bater com a medido.
2. **Me avisa que você está pronto** → eu disparo o gravador da câmera
   (`capturar.py`, ~4 min, 2 fps = ~480 frames).
3. Em **cada marca**: fique de pé ereto (pés juntos, os mesmos sapatos),
   **faça um joinha pra câmera e conte até 10**, depois anda pra próxima
   marca. O joinha marca o trecho de cada posição nos frames.
4. Me diga sua altura exata (**1,70 m** — vale conferir com trena) e a
   **altura da câmera** (opcional, melhora a conta).

Eu segmento os frames (joinha + posição parada), faço a **média** do pixel
do pé e do topo da cabeça em cada posição (~20 frames/posição = erro cai),
e rodo `calibrar_pessoa.py` → foco + pitch + yaw + posições.

### Modo B — com objetos (mais preciso, se quiser capricho)

1. **Altura da câmera**: meça com trena da câmera até o chão (ex.: 3,15 m).
2. **4 objetos iguais** (caixa/balde de ~30 cm serve — o tamanho é checagem
   extra, não é o que gera o mapa):
   - 2 **pertos** (3 a 6 m da câmera) — um à esquerda, um à direita
   - 2 **longe** (9 a 15 m) — também separados na lateral
   - IMPORTANTE: não coloque todos em linha reta (senão a conta degenera)
3. **Meça com trena, pra CADA objeto** (do ponto do chão ABAIXO da câmera):
   - `x` = distância pra frente (eixo da câmera, até o objeto)
   - `y` = deslocamento lateral (esquerda +, direita −; 0 se não der)
4. **Foto limpa** da visão da câmera com os objetos no lugar (print do app
   do NVR ou o alerta sem anotação) — me manda aqui.

## Eu faço (aqui)

5. Marco na imagem o **pixel do ponto de contato** de cada objeto com o chão.
6. Rodo `calibrar.py` → sai o `calib.json`:
   - homografia pixel→metro (erro de reprojeção medido)
   - **pitch e yaw estimados** + foco (responde sua pergunta dos dois eixos)
   - tabela: onde cada distância (2m, 4m, ... 20m) cai na imagem
7. Ligo no pipeline: alertas passam a dizer **"pessoa a X,X m da câmera"**
   e zonas podem virar **regras por distância** (ex.: alertar só < 4 m).

## Sobre azimute da câmera

Verificado: a câmera (fixa, via Miloco) **não expõe azimute/PTZ** — só o
stream de vídeo. Não faz falta: pitch e yaw saem da própria calibração,
medidos da realidade (melhor que metadado do fabricante).

**Convenção de yaw (importante):** o yaw reportado é relativo ao eixo
câmera→1ª posição (liberdade de gauge medida no selftest: o mundo pode
girar ao redor da câmera sem mudar os pixels). As DISTÂNCIAS não se
importam com isso — sempre corretas. Para azimute "absoluto" (norte),
seria preciso um referencial externo (bússola) — desnecessário aqui.

## Arquivos

- `calibrar.py` — modo objetos (selftest: `../.venv/bin/python calibrar.py --selftest`)
- `calibrar_pessoa.py` — modo pessoa de altura conhecida (selftest embutido)
- `calib.json` — gerado na calibração (entrada do pipeline)
