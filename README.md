# split-ledger

Mini split engine para um desafio técnico. Calcula taxas, distribui recebíveis entre múltiplos destinatários e registra tudo num livro de partidas dobradas que o próprio PostgreSQL mantém fechado.

## Stack

- Python 3.12 ou 3.13
- Django 5.2 + Django REST Framework
- PostgreSQL 17 (via Docker)
- pytest

## Como rodar

Precisa de Docker, Python e Poetry.

```bash
make install
make dev    # sobe o banco, cria as tabelas e serve em http://127.0.0.1:8000
```

Se as portas estiverem ocupadas, use `make dev PORT=8001` e a variável `DB_PORT` para o banco (padrão 55432).

## Endpoints

### POST /api/v1/payments

Confirma um pagamento. Exige o header `Idempotency-Key`.

**Request:**
```json
{
  "amount": "297.00",
  "currency": "BRL",
  "payment_method": "card",
  "installments": 3,
  "splits": [
    { "recipient_id": "producer_1", "role": "producer", "percent": 70 },
    { "recipient_id": "affiliate_9", "role": "affiliate", "percent": 30 }
  ]
}
```

**Response (201):**
```json
{
  "payment_id": "a1b2c3d4-...",
  "status": "captured",
  "gross_amount": "297.00",
  "platform_fee_amount": "16.04",
  "net_amount": "280.96",
  "refunded_amount": "0.00",
  "receivables": [
    { "recipient_id": "producer_1", "role": "producer", "amount": "196.67", "refunded_amount": "0.00" },
    { "recipient_id": "affiliate_9", "role": "affiliate", "amount": "84.29", "refunded_amount": "0.00" }
  ],
  "outbox_event": { "type": "payment_captured", "status": "pending" }
}
```

Repetir a mesma key com o mesmo pedido devolve a resposta original, com o header `Idempotent-Replayed: true`. Com outro pedido, retorna 409.

Erros: `400` pedido inválido ou sem key, `404` id desconhecido, `409` key usada em outro pedido, `422` a venda, o saldo ou o limite de parcelas não permite.

### POST /api/v1/checkout/quote

Simula o cálculo sem persistir nada. Mesma request do `/payments`, sem o header de idempotência. Útil para mostrar o breakdown de taxas antes de confirmar.

### GET /api/v1/payments/{id}

A venda, a situação (`captured`, `partially_refunded` ou `refunded`) e quanto cada um já devolveu.

### POST /api/v1/payments/{id}/refunds

Estorno parcial ou total: `{ "amount": "33.33" }`. Exige `Idempotency-Key`.

### POST /api/v1/recipients/{id}/payouts

Saque do saldo disponível: `{ "amount": "50.00" }`. Exige `Idempotency-Key`.

### GET /api/v1/recipients/{id}/balance

Saldo do recebedor, somado a partir do livro, com o disponível para saque e a dívida.

## Testes

```bash
make test
```

Cobre os 5 cenários do desafio: PIX à vista, CARD 3x split 70/30, arredondamento de centavo, idempotência (mesma key sem duplicata, key diferente com 409), além de validações de input, o comportamento do quote, as proteções do livro e pedidos simultâneos de estorno e saque. Os testes também rodam em PostgreSQL, porque é nele que estão as proteções.

## Decisões técnicas

### Precisão

Tudo `Decimal`, do serializer até o banco. Nunca passa por `float`. A taxa é calculada com `ROUND_HALF_UP` sobre o gross amount — então 297 × 5.40% = 16.038 vira 16.04.

### Livro de partidas dobradas

Cada venda vira uma operação cujos lançamentos somam zero. O dinheiro que entra é positivo, e o que a plataforma deve a alguém é negativo:

| Conta | Valor |
|---|---|
| `cash` | 297.00 |
| `platform_fees` | -16.04 |
| `recipient:producer_1` | -196.67 |
| `recipient:affiliate_9` | -84.29 |

O banco recusa uma operação que não soma zero e qualquer `UPDATE` ou `DELETE` nos lançamentos ([`0002_ledger_guards.py`](app/migrations/0002_ledger_guards.py)). A aplicação já grava certo, mas isso protege contra um bug futuro ou um ajuste manual.

O saldo não fica salvo: é a soma dos lançamentos do recebedor, então nunca diverge deles. O custo é uma consulta que cresce com o histórico.

### Estorno e dívida

Cada estorno é dividido pelo que ainda resta com cada participante, e não pelo percentual original. Aplicar 70/30 em cada parcial arredonda toda vez, e com o tempo alguém devolveria mais do que recebeu. Assim ninguém devolve mais do que tem, e estornar o que falta leva todos a exatamente zero. A plataforma devolve a taxa na mesma proporção.

O recebedor pode ficar com saldo negativo: o cliente não espera o vendedor ter dinheiro. A próxima venda paga a dívida sem código extra, porque ela é só um saldo negativo. Se o vendedor nunca mais vender, cobrar é uma decisão do negócio.

O estorno trava o pagamento, e o saque trava o recebedor. Vendas continuam entrando durante um saque.

### Taxas

Ficam em `fees.toml`, com valores fictícios. O arquivo é validado ao subir a aplicação: taxa negativa, quebrada ou que consumiria a venda inteira impede o start. Cada pagamento guarda a taxa cobrada em reais, então mudar o arquivo não altera vendas antigas.

### Distribuição de centavos

Usei largest remainder: calculo o `floor` de cada parte, em centavos inteiros, e distribuo os centavos restantes para quem tem maior fração descartada. Garante que `sum(receivables) == net_amount` exatamente. Arredondar cada parcela de forma independente seria mais simples, mas pode gerar ±1 centavo de divergência no total — num ledger isso não é aceitável. Em empate, o centavo vai para quem vem primeiro na lista, então o resultado é sempre o mesmo.

### Idempotência

A key, a venda e a resposta são gravadas na mesma transação ([`idempotency.py`](app/services/idempotency.py)). Por isso:

- repetir devolve exatamente a resposta original, mesmo que as regras tenham mudado no meio tempo;
- se a venda falha ou é recusada, a key não é gasta e pode ser usada de novo;
- dois pedidos simultâneos com a mesma key não viram duas vendas: o segundo espera o primeiro na chave primária e recebe a mesma resposta.

A key é obrigatória. Se fosse opcional, quem esquecesse poderia cobrar duas vezes sem perceber.

### Em produção monitoraria

- Latência p99 do `POST /payments`
- Taxa de 409 por `Idempotency-Key` — se subir, tem bug no cliente
- Lag da fila de outbox (`status = 'pending'` com `created_at` antigo)

### O que faria a seguir

Worker pra publicar os `OutboxEvent` pendentes.

## Uso de IA

Projetado por mim, implementado com agentes de IA (Claude Code) e validado por testes automatizados.

## PR

feature/payment-split-ledger → main
