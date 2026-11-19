# daily-reports Specification

## Purpose

Assegura que o relatório diário seja completo, derivado dos dados registrados e entregue com estado de sucesso ou falha representado corretamente.

## Requirements

### Requirement: Relatório completo mesmo com LLM inválido
O sistema SHALL produzir as quatro seções documentadas do relatório e SHALL usar o fallback determinístico quando a resposta do LLM estiver incompleta, truncada, malformada ou indisponível.

#### Scenario: Resposta contém apenas a primeira seção
- **WHEN** o LLM retornar texto não vazio sem todas as quatro seções obrigatórias
- **THEN** o sistema MUST NOT aceitar esse texto como relatório final e SHALL gerar o fallback com as quatro seções

#### Scenario: Resposta excede o limite de geração
- **WHEN** o provedor indicar que a resposta terminou por limite de tokens
- **THEN** o sistema SHALL descartar a resposta incompleta e usar o fallback determinístico

### Requirement: Entrada do LLM limitada sem perda de fatos críticos
O sistema SHALL agregar eventos rotineiros e limitar detalhes enviados ao LLM, preservando contagens exatas e os detalhes de alertas, acessos e sessões.

#### Scenario: Dia com milhares de passagens de veículos
- **WHEN** a janela contiver um volume de eventos que exceda o orçamento de entrada
- **THEN** o sistema SHALL enviar passagens rotineiras de forma agregada e SHALL manter os dados de segurança necessários ao relatório

### Requirement: Consolidação determinística dos totais
O sistema SHALL calcular contagens e totais a partir dos registros persistidos, sem depender do LLM para produzir esses valores.

#### Scenario: Relatório gerado com síntese do LLM
- **WHEN** o LLM produzir uma síntese textual aceita
- **THEN** os totais apresentados SHALL corresponder à consolidação dos registros da janela

### Requirement: Estado de geração e entrega observável
O sistema SHALL registrar sucesso de entrega somente após confirmação do canal, SHALL persistir o estado de geração e entrega de cada relatório (data, resultado e canal) de forma consultável após reinícios, e a CLI SHALL retornar falha quando a geração ou o envio solicitado falhar.

#### Scenario: Falha no envio agendado
- **WHEN** o canal recusar o relatório agendado
- **THEN** o sistema SHALL registrar erro de entrega e MUST NOT registrar que o relatório foi enviado

#### Scenario: Falha no envio pela CLI
- **WHEN** o usuário solicitar geração com envio e o canal retornar falha
- **THEN** a CLI SHALL informar a falha e retornar código diferente de zero

#### Scenario: Entrega agendada confirmada
- **WHEN** o canal confirmar a entrega do relatório agendado
- **THEN** o sistema SHALL persistir o registro da data como entregue, com o instante e o canal da confirmação

#### Scenario: Geração sem envio
- **WHEN** o relatório for gerado sem solicitação de envio
- **THEN** o sistema SHALL persistir o estado de gerado-sem-envio, distinto de entregue, e MUST NOT marcá-lo como entregue

#### Scenario: Estado consultável após reinício
- **WHEN** o processo reiniciar após uma geração ou entrega
- **THEN** o estado persistido SHALL permanecer consultável e SHALL refletir o resultado real da última tentativa daquela data

### Requirement: Relatório perdido é recuperado na subida
O daemon SHALL, ao iniciar, gerar e entregar os relatórios esperados ainda não entregues — o do dia anterior e o do dia corrente quando o horário local de geração já tiver passado — e SHALL usar o registro de entrega para não reenviar o que já foi confirmado.

#### Scenario: Subida após perda do relatório de ontem
- **WHEN** o daemon iniciar e o relatório do dia anterior não tiver registro de entrega confirmada
- **THEN** o sistema SHALL gerar e enviar o relatório daquela janela e SHALL registrar o resultado da tentativa

#### Scenario: Relatório já entregue não é reenviado
- **WHEN** o daemon iniciar e o relatório esperado já tiver entrega confirmada no registro
- **THEN** o sistema MUST NOT gerar nem enviar esse relatório novamente

#### Scenario: Subida antes do horário de geração
- **WHEN** o daemon iniciar antes do horário de geração do dia corrente
- **THEN** o relatório do dia corrente MUST NOT ser considerado perdido, e apenas o dia anterior SHALL ser verificado

#### Scenario: Falha na recuperação
- **WHEN** a geração ou o envio de um relatório recuperado falhar
- **THEN** o sistema SHALL registrar a falha daquela data e MUST NOT marcá-la como entregue

### Requirement: Geração de relatório por data
A CLI SHALL permitir gerar o relatório de uma data específica, com janela de 24 horas terminando no horário de geração daquela data, nomeando o arquivo com a data informada; a opção SHALL compor com a geração sem envio.

#### Scenario: Relatório de data passada
- **WHEN** o usuário solicitar a geração de uma data passada válida
- **THEN** o sistema SHALL consolidar a janela que termina no horário de geração daquela data e SHALL gravar o arquivo nomeado com essa data

#### Scenario: Data passada sem envio
- **WHEN** o usuário solicitar a geração de uma data passada com a opção de não enviar
- **THEN** o sistema SHALL gerar o arquivo sem enviá-lo ao canal e SHALL registrar o estado de gerado-sem-envio

#### Scenario: Data inválida ou futura
- **WHEN** a data informada for inválida ou futura
- **THEN** a CLI SHALL informar o erro e retornar código diferente de zero, sem gerar arquivo

### Requirement: Falha do relatório agendado é sinalizada ao usuário
Quando a geração ou a entrega do relatório agendado falhar, o sistema SHALL tentar avisar o usuário pelo canal configurado, sem substituir o registro da falha; se o aviso também falhar, a falha SHALL permanecer registrada e logada.

#### Scenario: Entrega recusada gera aviso
- **WHEN** o relatório agendado falhar na geração ou na entrega
- **THEN** o sistema SHALL registrar a falha e SHALL tentar enviar um aviso de falha pelo canal configurado

#### Scenario: Aviso também falha
- **WHEN** o aviso de falha não puder ser entregue pelo canal
- **THEN** a falha do relatório SHALL permanecer registrada e logada, e o sistema MUST NOT marcar o relatório como entregue
