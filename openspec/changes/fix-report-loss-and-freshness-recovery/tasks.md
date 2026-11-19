# Tasks

## 1. Recuperação de frescura por FAIL sustentado

- [x] 1.1 Adicionar `capture_age_fail_persist_s` a `PipelineLimits` (`CAPTURE_AGE_FAIL_PERSIST_SECONDS`, `_positive_float`, padrão 120.0) e incluí-lo na linha de log de startup do pipeline; verificar com novos casos em `tests/test_limits.py` (ausente/inválido → padrão conservador) passando
- [x] 1.2 Implementar o gatilho sustentado no leitor: `_fail_since` marca na primeira idade observada > FAIL, limpa em idade observada ≤ FAIL, dispara com persistência ≥ limite e última idade observada > FAIL; idade desconhecida não marca nem limpa; cooldown compartilhado com o gatilho imediato (> 300 s), que permanece; resetar `_fail_since` em `_prepare_resync`; verificar com novos testes em `tests/test_live_pipeline.py`: platô 182 s sustentado dispara, pico transitório não dispara, idade desconhecida não dispara, cooldown respeitado, recuperação observada zera a persistência
- [x] 1.3 Atualizar `.env.example` (novo limite com comentário) e a seção de frescura do README (gatilho por FAIL sustentado, banda morta fechada, escada preservada); verificar que os valores documentados batem com os padrões de `settings.py`

## 2. Registro de entrega auditável

- [x] 2.1 Criar tabela `report_deliveries` em `_SCHEMA` (colunas conforme design.md) e métodos no Store de registro (upsert por `report_date`, última tentativa vence, `delivered_at`/`channel` só com confirmação) e consulta por data; verificar com novo caso em `tests/test_store_migration.py` (banco legado ganha a tabela no startup sem perder registros) e testes de upsert/consulta passando
- [x] 2.2 Registrar todos os desfechos em `run_scheduled_report` e `generate_report_now` (`delivered`, `generated_not_sent`, `delivery_failed`, `generation_failed`; data-chave = data do relatório, não o relógio do envio); atualizar os stubs de `generate_report` em `tests/test_report_delivery.py` para aceitar o kwarg `now`; verificar com testes que cada desfecho grava o estado correto e que falha de canal nunca marca `delivered`
- [x] 2.3 Adicionar aviso de falha best-effort no agendado (`notifier.send` em try/except nos ramos de falha, sem mascarar registro/log original); verificar com teste: canal recusa → aviso tentado (spy); aviso também falha → falha permanece registrada e logada, não `delivered`
- [x] 2.4 Documentar na seção "Relatório diário" do README o registro persistido e o aviso de falha; verificar que o comportamento descrito corresponde aos testes do grupo

## 3. Catch-up no startup do daemon

- [x] 3.1 Implementar job one-shot de catch-up em `run_daemon` (executor thread): datas esperadas = ontem + hoje se agora local ≥ 22:00; pular datas com registro `delivered`; gerar com `now = D 22:00` local, enviar e registrar; verificar com testes (relógio/store controlados): ontem sem entrega → gera+envia+registra; já entregue → nenhuma chamada; antes das 22h → hoje não verificado; falha na recuperação → registrada, não `delivered`
- [x] 3.2 Documentar o catch-up na seção "Relatório diário" do README (datas cobertas, idempotência pelo registro, limite anti-spam); verificar que o texto descreve exatamente os cenários testados em 3.1

## 4. Geração por data e backfill

- [x] 4.1 Adicionar `--date YYYY-MM-DD` à CLI (exige `--generate-report-now`; data inválida ou futura → erro + exit 1 sem arquivo; `now = datetime(data, 22:00, tz local)`; compõe com `--no-send` e registra o estado); verificar com testes: data passado válida chama `generate_report` com o `now` correto e nome de arquivo da data, inválida/futura retorna ≠ 0 sem gerar, `--no-send` registra `generated_not_sent`
- [x] 4.2 Executar o backfill de 13–18/11/2026 com `--generate-report-now --date <D> --no-send` antes de os eventos de 13/11 saírem da retenção (~20/11); verificar que os 6 arquivos `reports/relatorio_2026-11-13.md` … `relatorio_2026-11-18.md` existem com as quatro seções e totais batendo com a consolidação SQL, e registros `generated_not_sent` no banco (se alguma data já expirou, regenerar as restantes e anotar a lacuna)
- [x] 4.3 Documentar o comando de backfill e a ressalva da retenção de 7 dias no README; verificar que o comando documentado roda como escrito

## 5. Deploy, remoção do cron e verificação integrada

- [x] 5.1 Fazer backup consistente do banco conforme README (parar serviço, `sqlite3.backup`); verificar que o arquivo de backup existe e abre com os registros intactos
- [x] 5.2 Deploy do código + restart manual único; verificar no journal: startup loga o novo limite, catch-up gera e envia o relatório de ontem (registro `delivered` no banco) e o platô dispara `resync solicitado` por persistência (idade < 300 s) em ~10–15 min de observação
- [x] 5.3 Remover a linha `*/10 ... systemctl --user restart casa-monitor` do crontab do usuário preservando as demais (backup-diario, backup-drive, sync-transferencia, gait-learn, @reboot); verificar `crontab -l` sem a linha e journal sem restarts :X0:01 por ≥ 1 h
- [x] 5.4 Smoke final: `--generate-report-now --no-send` gera o arquivo do dia e registra `generated_not_sent`; suíte completa `pytest` verde; verificar saída da CLI (exit 0) e contagem de testes

## 6. Reconciliação event-alerts (escopo expandido aprovado)

- [x] 6.1 Reparar o fixture `_pipe` em `tests/test_alerts.py` (atributos `_alert_last_any` e `_alert_burst` ausentes desde a janela global de 04/11); verificar que os 4 testes que falhavam por `AttributeError` passam
- [x] 6.2 Reescrever os 2 testes divergentes (debounce do tipo com janela global; rajada multitype suprimida até o fim da janela, relógios por tipo intactos) usando as constantes reais de produção; verificar suíte completa `pytest` verde

## Workflow follow-up

- Verificar a entrega real das 22h de hoje (19/11, primeiro ciclo após o deploy: arquivo + Telegram + registro `delivered`) e monitorar 24 h: cadência de resync/restart de container, queda das violações de frescura, nenhum relatório perdido.
- Observar o gatilho sustentado em produção no próximo platô noturno (~182 s legível por ≥ 120 s): esperado `resync solicitado: violação sustentada` com idade < 300 s. A 5.2 foi aceita em 19/11 por decisão do usuário com a evidência disponível (5 testes unitários do caminho sustentado + 2,5 h de produção com comportamento correto nos eventos reais: 3 resyncs imediatos recuperados, transitório e violação legível curta sem disparo, zero restarts do cron); o platô não ocorreu no período diurno.
- Arquivar a mudança após a verificação acima e o review do projeto (`/opsx-archive`).