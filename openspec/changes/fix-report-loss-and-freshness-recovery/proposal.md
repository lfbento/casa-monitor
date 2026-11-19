# Proposal

## Why

O relatório diário das 22h — produto principal do sistema — não é gerado nem entregue desde 13/11/2026: o cron `*/10 * * * * systemctl --user restart casa-monitor` (readicionado na noite de 12/11) mata o daemon ~1 s depois de o APScheduler disparar o job, no meio da chamada ao LLM (~55 s); o `CancelledError` escapa do `except Exception` e a falha é silenciosa, sem catch-up. O cron existe como contenção de um problema real: o backlog do Miloco estaciona num platô de ~182 s de idade de captura — acima do limite de violação (60 s) e abaixo do limiar de recuperação imediata (300 s) — uma banda morta em que o resync nunca dispara e o sistema serve conteúdo atrasado indefinidamente (74 violações só em 19/11, 59 delas no platô).

## What Changes

- **Fechar a banda morta da frescura**: o ciclo de recuperação (resync) passa a disparar também quando a idade de captura permanece acima do limite de violação por um tempo de persistência configurável, e não apenas quando excede o limiar de recuperação imediata. A escada existente é preservada: espera de teardown → reconexão → janela de estabilização → veredito → restart do container com cooldown.
- **Remover o cron `*/10`** do crontab do usuário (operação no host), depois de a recuperação in-process cobrir o platô. O `Restart=always` da unit systemd permanece para crashes reais.
- **Registro de entrega auditável**: nova tabela `report_deliveries` (migração aditiva e idempotente) registrando geração, entrega confirmada e falhas do relatório agendado e da CLI — hoje o estado só existe em logs.
- **Catch-up no startup do daemon**: relatórios esperados e não entregues (ontem; hoje se o horário local já passou das 22h) são gerados e enviados na subida, de forma idempotente pelo registro. Reinícios/deploy não perdem mais o relatório do dia.
- **Falha do relatório agendado é notificada**: tentativa best-effort de aviso no canal do usuário (precedente: alerta de stream mudo), em vez de falha apenas logada.
- **Backfill por data**: `--generate-report-now --date YYYY-MM-DD` gera o relatório de qualquer data (janela terminando às 22h locais do dia), componível com `--no-send`; regenerar os 6 relatórios perdidos (13–18/11) a partir dos eventos ainda persistidos.
- **Reconciliação `event-alerts` (escopo expandido aprovado pelo usuário)**: a janela global de silêncio entre alertas (rajadas multitype → 1 alerta, implementada na mudança arquivada de 04/11) passa a ser contrato explícito na spec; o fixture e os 2 testes de alerta desatualizados são reparados/alinhados — as 6 falhas pré-existentes em `test_alerts.py` deixam de bloquear a suíte verde.
- Documentação atualizada: README (recuperação no FAIL sustentado, catch-up, backfill, remoção do cron) e `.env.example` (novo limite).

## Capabilities

### New Capabilities

Nenhuma — os comportamentos afetados pertencem a capacidades existentes.

### Modified Capabilities

- `daily-reports`: o estado de geração/entrega passa a ser persistido e auditável (não apenas logado); relatórios perdidos são recuperados no startup; a CLI ganha geração por data; falha do agendado tenta avisar o usuário.
- `live-frame-pipeline`: a recuperação de conteúdo atrasado passa a disparar também por violação sustentada da idade de captura (persistência configurável), fechando a banda entre o limite de violação e o limiar de recuperação imediata.
- `event-alerts`: o debounce por tipo passa a coexistir explicitamente com a janela global de silêncio; rajadas multitype dentro da janela viram um alerta, sem reiniciar os relógios por tipo.

## Impact

- Código: `pipeline.py` (gatilho de FAIL sustentado no leitor), `settings.py` (novo limite `CAPTURE_AGE_FAIL_PERSIST_SECONDS`), `db/store.py` (tabela `report_deliveries` + métodos de registro/consulta), `main.py` (catch-up no daemon, `--date`, registro em `run_scheduled_report` e `generate_report_now`, aviso de falha). `report/daily_report.py` já aceita `now` — sem mudança estrutural.
- Banco: tabela nova `report_deliveries`; migração aditiva no padrão existente; eventos/sessões/pessoas preservados.
- Configuração: `CAPTURE_AGE_FAIL_PERSIST_SECONDS` (novo, padrão conservador); demais limites inalterados.
- Operação: remoção da linha `*/10` do crontab do usuário (fora do repositório); unit systemd inalterada; backfill dos 6 relatórios deve rodar antes de os eventos de 13/11 saírem da retenção de 7 dias (~20/11).
- Testes: `test_live_pipeline.py` (gatilho sustentado + cooldown), `test_report_delivery.py` (registro, catch-up, aviso de falha, `--date`), `test_store_migration.py` (tabela nova em banco legado), `test_alerts.py` (fixture reparado + 2 testes alinhados à janela global).
- Fora de escopo: patch do Miloco (`~/.local/opt/miloco-fix` — buffer/largura), relógio da câmera, projeto gait-assinatura, mudança do horário das 22h ou do canal de entrega, restart do container fora da escada existente.