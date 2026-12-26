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

Confirma um pagamento. Aceita o header `Idempotency-Key`.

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
  "payment_id": "pmt_a1b2c3d4-...",
  "status": "captured",
  "gross_amount": "297.00",
  "platform_fee_amount": "16.04",
  "net_amount": "280.96",
  "receivables": [
    { "recipient_id": "producer_1", "role": "producer", "amount": "196.67" },
    { "recipient_id": "affiliate_9", "role": "affiliate", "amount": "84.29" }
  ],
  "outbox_event": { "type": "payment_captured", "status": "pending" }
}
```

Idempotência via header `Idempotency-Key`: mesma key + mesmo payload retorna 200 com o resultado original; mesma key + payload diferente retorna 409. Sem o header, o endpoint processa normalmente sem proteção contra duplicatas.

### POST /api/v1/checkout/quote

Simula o cálculo sem persistir nada. Mesma request do `/payments`, sem o header de idempotência. Útil para mostrar o breakdown de taxas antes de confirmar.

### GET /api/v1/recipients/{id}/balance

Saldo do recebedor, somado a partir do livro.

## Testes

```bash
make test
```

Cobre os 5 cenários do desafio: PIX à vista, CARD 3x split 70/30, arredondamento de centavo, idempotência (mesma key sem duplicata, key diferente com 409), além de validações de input, o comportamento do quote e as proteções do livro. Os testes também rodam em PostgreSQL, porque é nele que estão as proteções.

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

### Taxas

Ficam em `fees.toml`, com valores fictícios. O arquivo é validado ao subir a aplicação: taxa negativa, quebrada ou que consumiria a venda inteira impede o start. Cada pagamento guarda a taxa cobrada em reais, então mudar o arquivo não altera vendas antigas.

### Distribuição de centavos

Usei largest remainder: calculo o `floor` de cada parte, em centavos inteiros, e distribuo os centavos restantes para quem tem maior fração descartada. Garante que `sum(receivables) == net_amount` exatamente. Arredondar cada parcela de forma independente seria mais simples, mas pode gerar ±1 centavo de divergência no total — num ledger isso não é aceitável. Em empate, o centavo vai para quem vem primeiro na lista, então o resultado é sempre o mesmo.

### Idempotência

`Idempotency-Key` no header é opcional. Quando presente, o payload é serializado em JSON canônico (chaves ordenadas, `Decimal` normalizado para dois casas) e transformado em SHA-256. O hash fica gravado no Payment.

- Mesma key + mesmo hash → 200 com o resultado original, sem side effects
- Mesma key + hash diferente → 409, o cliente reutilizou a key com outro payload
- Race condition de requests simultâneas → o `unique=True` do banco lança `IntegrityError`, capturado e tratado retornando 200

### Em produção monitoraria

- Latência p99 do `POST /payments`
- Taxa de 409 por `Idempotency-Key` — se subir, tem bug no cliente
- Lag da fila de outbox (`status = 'pending'` com `created_at` antigo)

### O que faria a seguir

Worker pra publicar os `OutboxEvent` pendentes e um `GET /api/v1/payments/{id}` pra consulta.

## Uso de IA

Projetado por mim, implementado com agentes de IA (Claude Code) e validado por testes automatizados.

## PR

feature/payment-split-ledger → main
