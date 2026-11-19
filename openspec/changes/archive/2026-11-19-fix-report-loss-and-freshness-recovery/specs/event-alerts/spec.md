# Spec Delta

## MODIFIED Requirements

### Requirement: Debounce baseado no último alerta entregue
O sistema SHALL calcular o cooldown por tipo de evento a partir do último alerta efetivamente entregue, sem reiniciá-lo para eventos suprimidos ou malsucedidos, e SHALL aplicar uma janela global de silêncio entre quaisquer alertas entregues, de modo que rajadas de tipos diferentes virem um único alerta.

#### Scenario: Sequência contínua de eventos
- **WHEN** eventos do mesmo tipo ocorrerem antes e depois do término do cooldown desde a última entrega bem-sucedida
- **THEN** o sistema SHALL suprimir os eventos dentro do cooldown ou da janela global e SHALL permitir o primeiro evento elegível após o término de ambos

#### Scenario: Tipos de alerta independentes
- **WHEN** dois tipos diferentes de alerta ocorrerem dentro do mesmo intervalo
- **THEN** cada tipo SHALL manter seu próprio estado de debounce, e a supressão pela janela global MUST NOT reiniciar o relógio do tipo suprimido

#### Scenario: Rajada multitype dentro da janela global
- **WHEN** um alerta de outro tipo ocorrer dentro da janela global de silêncio desde a última entrega
- **THEN** o sistema SHALL suprimir esse alerta e SHALL registrar a supressão como condição observável

#### Scenario: Entrega após a janela global
- **WHEN** um alerta ocorrer após o término da janela global de silêncio e do cooldown do seu tipo
- **THEN** o sistema SHALL entregá-lo e SHALL atualizar o relógio global e o relógio do tipo entregue