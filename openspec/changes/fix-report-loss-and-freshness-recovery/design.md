# Design

## Context

Ver proposal.md — Why. Mecanismos atuais que moldam a abordagem:

- Recuperação de frescura: `_maybe_request_resync` (pipeline.py) dispara só quando `capture_age > capture_age_resync_s` (300 s), com cooldown igual ao limiar; é chamado no leitor (`_read_frames`) a cada frame decodado, com a idade do OSD (cache de 30 s entre leituras). `_prepare_resync` reseta o tracker (`engine.reset()`), mas o processo e o agendador sobrevivem. Escada: teardown → espera 10 s → reconexão → settle 60 s (menor idade da janela) → veredito; "bloqueado" → `_attempt_container_restart` (cooldown 1800 s, `MILOCO_AUTO_RESTART`). O watchdog de 60 s só loga a violação; já existe precedente de aviso Telegram best-effort (stream mudo).
- Relatório: APScheduler cron 22:00 (America/Sao_Paulo) dentro do daemon; `run_scheduled_report` → `generate_report(store, now=None)` — **já aceita `now`**; janela `now−24h..now`; arquivo `relatorio_YYYY-MM-DD.md` — → `notifier.send` (bool, confirmação do canal). Estado só em logs. CLI `--generate-report-now [--no-send]`. Geração medida: ~55 s (SQL + LLM).
- Banco: `Store._migrate` aditivo/idempotente (`PRAGMA table_info` + `ALTER TABLE`); `_SCHEMA` com `CREATE TABLE IF NOT EXISTS` roda em todo startup; WAL. `purge_older_than(7)` roda no `finally` de `run()` — a cada shutdown, inclusive os do cron.
- Host: cron `*/10` reinicia a unit; `Restart=always RestartSec=15` permanece para crashes.
- Evidência: platô 181–183 s (59/74 violações de 19/11); 168 resyncs e 20 restarts de container desde 13/11 (só nos picos > 300 s); relatórios 13–18/11 ausentes, zero logs de falha; eventos de 12/11 em diante persistidos com descrições VLM.

## Goals / Non-Goals

**Goals:**
- Recuperação dispara no platô (FAIL sustentado) sem flap em picos transitórios, reutilizando a escada existente.
- Entrega do relatório sobrevive a reinícios/deploy; estado auditável no banco; perda recente recuperada automaticamente com limite anti-spam.
- Backfill das datas perdidas a partir dos eventos persistidos.

**Non-Goals:**
- Não mudar horário (22h), canal, APScheduler, retenção de 7 dias, nem o patch do Miloco.
- Não preservar tracks através de resync (`engine.reset()` permanece — fragmentação de passagens em resync é comportamento existente).
- Não adicionar shutdown gracioso com drain de jobs em voo.

## Decisions

### 1. Gatilho de FAIL sustentado no leitor, não no watchdog
Rastrear `_fail_since` (monotonic) onde a idade é observada a cada frame decodado, junto a `_maybe_request_resync`: marca na primeira idade observada > `capture_age_fail_s`; limpa quando idade observada ≤ fail; dispara quando `now − _fail_since ≥ capture_age_fail_persist_s` **e** a última idade observada > fail. Idade desconhecida (OSD ilegível) não marca nem limpa — ausência de evidência não fabrica violação nem recuperação (spec: cenário "Ausência de evidência"). Novo limite `CAPTURE_AGE_FAIL_PERSIST_SECONDS`, padrão 120 s (~4 observações OSD a 30 s; platô 182 s ≫ FAIL 60 s). O gatilho imediato (> 300 s) permanece; ambos compartilham o cooldown `_last_resync_attempt`.
- Alternativa rejeitada: avaliar persistência no watchdog de 60 s via `_last_capture_age_s` — esse campo só atualiza em frame *processado*; o gate de movimento derruba a cadência para 0,1 fps à noite e o watchdog ficaria cego ao platô.
- Alternativa rejeitada: baixar `CAPTURE_AGE_RESYNC_SECONDS` para 60 s — dispara em pico transitório, sem semântica de persistência, e confunde recuperação imediata com sustentada.

### 2. Remover o cron `*/10` somente após o deploy do código
A contenção só sai quando a recuperação in-process cobrir o platô (ordem no Migration Plan). `Restart=always` fica. Alternativa rejeitada (escopo "só relatório"): manter o cron e mover o relatório para cron externo 22:05 — preservaria 144 restarts/dia de churn (reset de tracker, reload YOLO na GPU, login WS) e dois agendadores para raciocinar; o usuário escolheu a causa raiz.

### 3. Registro de entrega: tabela nova `report_deliveries`, upsert por data
```sql
CREATE TABLE IF NOT EXISTS report_deliveries (
  report_date TEXT PRIMARY KEY,
  generated_at TEXT,
  delivered_at TEXT,
  channel TEXT,
  status TEXT NOT NULL,
  path TEXT,
  error TEXT
);
```
Em `_SCHEMA` (bancos existentes recebem via `executescript` no startup — tabela nova não precisa do caminho `ALTER TABLE`). Status: `delivered | generated_not_sent | delivery_failed | generation_failed`. Upsert por tentativa (`INSERT ... ON CONFLICT(report_date) DO UPDATE`); `delivered_at`/`channel` só preenchidos com confirmação do canal; a última tentativa vence. Métodos no Store: registrar tentativa e consultar por data. `run_scheduled_report` e `generate_report_now` registram todos os desfechos; a data-chave vem da data do relatório (nome do arquivo / `now` passado), não do relógio no instante do envio.
- Alternativa rejeitada: histórico append-only — catch-up só precisa do estado da última tentativa; logs já guardam o histórico completo.

### 4. Catch-up como job one-shot no startup do daemon
Em `run_daemon`, agendar job imediato (executor thread do APScheduler, não bloqueia a subida do pipeline): datas esperadas = [ontem] + [hoje se agora local ≥ 22:00]; para cada uma sem registro `delivered`, gerar (`now = D 22:00` local) + enviar + registrar. Idempotente pelo registro; limitado a 2 datas — lacunas mais antigas vão para o backfill CLI, evitando rajada de mensagens no primeiro deploy. O job das 22:00 também registra; não há duplo envio da mesma data porque cada tentativa consulta/grava o registro e o job cron só dispara para o dia corrente às 22:00.
- Alternativa rejeitada: catch-up síncrono antes de `pipe.run()` — atrasaria a captura em ~1 min por relatório perdido (LLM).
- Alternativa rejeitada: varrer os últimos 7 dias — até 7 mensagens Telegram na primeira subida; histórico é decisão deliberada via CLI.

### 5. Aviso de falha best-effort no agendado
Nos ramos de falha de `run_scheduled_report`, tentar `notifier.send("⚠️ relatório 22h falhou: ...")` em try/except; nunca mascarar o registro/log da falha original. Precedente: alerta de stream mudo no watchdog. Canal fora do ar → aviso falha, registro + ERROR permanecem.

### 6. Backfill pelo parâmetro `now` já existente; CLI `--date`
`--date YYYY-MM-DD` exige `--generate-report-now`; data inválida ou futura → erro + exit 1 sem gerar arquivo. `now = datetime(data, 22:00, tz local)`; janela e nome do arquivo saem do `generate_report` atual — **zero mudança em `report/daily_report.py`**. Compõe com `--no-send` (registra `generated_not_sent`). Backfill de 13–18/11 roda com `--no-send` (arquivos em `reports/`, sem ruído no Telegram). Atenção: o purge de 7 dias roda a cada shutdown; eventos de 13/11 expiram ~20/11 → backfill cedo no plano.
- Nota: os stubs de `generate_report` em `test_report_delivery.py` (`lambda store: ...`) precisam aceitar o kwarg `now` quando os callers passarem a usá-lo.

### 7. SIGTERM durante o relatório: sem tratamento especial
Com o cron removido, restarts são raros (deploy/manual); catch-up + registro cobrem a perda no próximo startup. `CancelledError` continua escapando do `except Exception` (é `BaseException`), mas a consequência deixa de ser perda permanente. Alternativa rejeitada: signal handler com drain de jobs — escopo desproporcional para o benefício restante.

### 8. Reconciliação event-alerts (escopo expandido aprovado)
A suíte revelou 6 falhas pré-existentes em `test_alerts.py`: o fixture `_pipe` não seta `_alert_last_any`/`_alert_burst` (4 × `AttributeError`) e 2 testes codificam o comportamento anterior à janela global de 04/11 (`ALERT_GLOBAL_QUIET_S=90`), divergindo também da spec `event-alerts`. Decisão do usuário: reconciliar nesta mudança. A janela global é o contrato pretendido (rajada motoboy = 4 tipos → 1 alerta); o delta de spec a torna explícita. Fixture reparado com `_alert_last_any=-1000.0` (sentinela "nunca entregue" compatível com relógio fake iniciando em 0) e `_alert_burst={}`. Os 2 testes são reescritos com as constantes reais (sem monkeypatch de `ALERT_GLOBAL_QUIET_S`): o segundo envio do debounce acontece após a janela de 90 s; a rajada multitype verifica supressão dentro da janela e entrega após, com relógios por tipo intactos. Alternativa rejeitada: deixar as falhas como pré-existentes e estreitar a 5.4 — o usuário escolheu expandir.

## Risks / Trade-offs

- [Platô se reforma após cada resync → churn de recuperação a cada ~5–10 min, com reset de tracker fragmentando passagens] → mesma semântica do cron atual, porém in-process, menos frequente e sem matar o agendador; cooldowns limitam a taxa; restart de container (≤ 1/30 min) recria a sessão P2P e tende a zerar o backlog da instância da câmera. Observar cadência de `resync solicitado`/`Miloco reiniciado` nas 24 h pós-deploy.
- [Remover o cron antes do deploy traz de volta o atraso de horas] → ordem estrita: deploy → verificar recuperação no FAIL sustentado em log → só então remover a linha do crontab.
- [Backfill corre contra o purge de 7 dias (13/11 expira ~20/11)] → tarefa de backfill logo após a CLI; se a data expirou, regenerar as restantes e registrar a lacuna.
- [Catch-up entrega o relatório de ontem de manhã (atrasado)] → relatório atrasado é melhor que ausente; registro torna a lacuna auditável; limite de 2 datas impede rajada.
- [LLM indisponível no catch-up/backfill] → fallback determinístico existente garante as quatro seções; entrega ainda é registrada.
- [Upsert perde histórico de tentativas] → logs retêm o histórico; a semântica de última tentativa é exatamente o que o catch-up consulta.
- [Restart manual durante a geração ainda mata o job] → aceito (decisão 7); catch-up recupera no próximo startup.

## Migration Plan

1. Implementar + testes (nenhuma mudança no host ainda).
2. Backfill 13–18/11 com `--date ... --no-send`, antes de o purge de 7 dias alcançar 13/11 (~20/11).
3. Backup consistente do banco conforme README (parar serviço, `sqlite3.backup`).
4. Remover a linha `*/10` do crontab do usuário (`crontab -l` → backup → filtrar a linha exata → `crontab -`), preservando as demais (backup-diario, backup-drive, sync-transferencia, gait-learn, @reboot). **Ordem ajustada na implementação**: a remoção precede o restart de verificação porque o cron mata o processo a cada 10 min e o gatilho sustentado exige ~8 min contínuos de observação; o backstop durante a janela de verificação permanece inalterado (gatilho imediato de 300 s + restart de container com cooldown).
5. Deploy do código (working tree executado pela unit) + restart manual único. Verificar: log de startup com o novo limite; catch-up gera e envia o relatório de ontem (18/11) na primeira subida; platô dispara `resync solicitado` por persistência (idade < 300 s) em ~8–15 min de observação.
6. Verificar o relatório das 22:00 do dia seguinte (entrega + registro `delivered`) e monitorar 24 h: ausência de restarts :X0:01, cadência de resync, queda das violações de frescura.

Rollback: restaurar a linha do cron (contenção volta), reverter o código, restaurar o backup do banco se necessário — a tabela nova é aditiva e não bloqueia o código anterior.

## Open Questions

- O padrão de 120 s para `CAPTURE_AGE_FAIL_PERSIST_SECONDS` pode precisar de ajuste fino após observar a cadência real de resyncs pós-deploy (mais curto = recupera antes, mais churn; mais longo = mais tempo servindo conteúdo atrasado). É knob de configuração, não muda specs nem abordagem.