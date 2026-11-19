# Spec Delta

## MODIFIED Requirements

### Requirement: Recuperação de conteúdo atrasado
O sistema SHALL detectar quando a idade de captura crescer de forma persistente — tanto ao exceder o limite de recuperação imediata quanto ao permanecer acima do limite de violação pelo tempo de persistência configurado — e SHALL executar uma recuperação que force a fonte a fornecer conteúdo recente, em vez de processar horas de atraso; o conteúdo descartado MUST NOT gerar evento e o resultado da recuperação SHALL ser registrado como recuperado ou bloqueado.

#### Scenario: Idade de captura crescente
- **WHEN** a idade de captura exceder o limite de recuperação configurado
- **THEN** o sistema SHALL executar o ciclo de recuperação e SHALL registrar a idade antes e depois

#### Scenario: Platô acima do limite de violação
- **WHEN** a idade de captura permanecer acima do limite de violação, abaixo do limite de recuperação imediata, pelo tempo de persistência configurado
- **THEN** o sistema SHALL executar o ciclo de recuperação e SHALL registrar a idade antes e depois

#### Scenario: Pico transitório de violação
- **WHEN** a idade de captura exceder o limite de violação mas voltar a ficar dentro do limite antes de completar o tempo de persistência
- **THEN** o sistema MUST NOT executar recuperação por persistência

#### Scenario: Ausência de evidência não dispara recuperação
- **WHEN** a idade de captura estiver desconhecida porque o instante gravado não pôde ser lido
- **THEN** o sistema MUST NOT disparar recuperação por persistência apenas a partir dessa ausência de evidência

#### Scenario: Intervalo mínimo entre recuperações
- **WHEN** uma recuperação já tiver sido executada dentro do intervalo mínimo configurado
- **THEN** o sistema MUST NOT iniciar outra recuperação antes de o intervalo completar

#### Scenario: Recuperação bloqueada por outro cliente
- **WHEN** a fonte mantiver o conteúdo atrasado porque outro cliente impede o encerramento do stream
- **THEN** o sistema SHALL registrar que a recuperação foi bloqueada e SHALL manter a violação de frescor observável, sem retry silencioso

#### Scenario: Reconexão após queda
- **WHEN** o stream reconectar após uma queda
- **THEN** o sistema SHALL retomar do ponto mais recente disponível e MUST NOT reproduzir o intervalo acumulado durante a queda

### Requirement: Limites de frescor configuráveis
O sistema SHALL permitir configurar os limites de aviso e de violação da idade de captura e o tempo de persistência da violação que dispara a recuperação, aplicando padrões conservadores e registrando-os quando a configuração estiver ausente ou inválida.

#### Scenario: Configuração ausente ou inválida
- **WHEN** os limites de frescor não estiverem definidos ou contiverem valores inválidos
- **THEN** o sistema SHALL usar os valores padrão e SHALL registrá-los no início do pipeline