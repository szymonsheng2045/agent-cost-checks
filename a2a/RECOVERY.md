# Exact receipt recovery and duplicate-write protection · v0.8.0

[English](#en) · [简体中文](#zh-cn) · [Español](#es) · [Português (Brasil)](#pt-br)

[Setup on the web](https://a2a-crucible.xyz/a2a-receipt-monitor/#watch) · [Sender ZIP](https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.8.0/a2a-crucible-sender.zip) · [Integration code](#integration-code) · [SQLite receipt contract](#sqlite-receipt-contract)

## en

Run the private journal watcher near the sender. The optional destination database supplies authoritative receipts, keyed by the authenticated scope, original message ID and physical attempt ID. The watcher reads it in SQLite read-only mode, restores exact terminal receipts, and enriches ordinary receipts with durable record IDs. Unresolved cases stay open. It never requests a new business action.

1. Unzip the SDK and run the first command with synthetic data. Expect two exact receipts recovered and one destination write. The unrelated attempt remains unresolved.
2. If your app maintains a receiver database, expose the [receipt contract](#sqlite-receipt-contract). Start the second command using the actual paths. If both sides are under your control, use the [guard](#integration-code) to bind the result and the physical attempt in the transaction that writes the business record.
3. The local watcher checks every 30 seconds. The optional hosted service receives incident status, reason counts and heartbeat, including an unavailable source or a resolved incident. Pair after starting the 24-hour no-card preview. It can notify Slack or Discord. Renewal is US$15/month after any introductory discount.

```sh
python3 -m a2a_crucible watch --recovery-demo --lang en
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --lang en
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --cloud --lang en
```

Stop accidental repeat dispatches with `hold_retries=True` on the dedicated SenderAudit or journal.begin. It blocks any repeat of an operation already in the same sender journal, including a completed operation. It does not return the old business result. The application can retrieve that result via its own authorized reads. It does not cover old attempts without stable operation IDs, other sender journals or external systems.

For SQLite business effects in a destination you control, execute_once enforces one write for the same authenticated scope, operation and payload fingerprint. A different payload under the same key is rejected. Its callback must execute all business writes in the supplied transaction. It cannot make arbitrary network requests, emails, payments or third-party writes atomic. Use destination-native idempotency for those systems and hold ambiguous outcomes for investigation.

## zh-CN

监控程序在发送端本机运行。可选的接收端 SQLite 返回权威回执。只按已认证的作用域、原始消息 ID 与实际发送 ID 精确匹配，自动补记终态回执，并补齐已收到回执对应的持久业务记录 ID。无确切证据的任务继续告警，恢复过程只读接收端。

1. 解压 SDK。第一条命令使用合成数据自动演示，两条精确回执恢复、同一笔业务只写入一次，另一笔未知结果仍待核查。
2. 自有接收端提供[回执数据契约](#sqlite-receipt-contract)，第二条命令指定两份数据库。能控制接收端时，使用[事务保护](#integration-code)，把业务写入、结果及发送绑定一并提交。
3. 本地每 30 秒核对。可选托管服务接收状态、分类计数与心跳，能通知 Slack 或 Discord。先使用 24 小时免绑卡试用再配对，优惠后每月续费 15 美元。

```sh
python3 -m a2a_crucible watch --recovery-demo --lang zh-CN
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --lang zh-CN
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --cloud --lang zh-CN
```

SenderAudit 或 journal.begin 的 `hold_retries=True` 会阻止同一发送账本中已记录业务键的再次发送，包括已完成任务。原结果需要应用自己的授权只读查询。没有稳定业务键的历史尝试、不同发送账本和外部系统需要独立核对。

execute_once 在自有 SQLite 接收端事务内按已认证作用域、稳定业务键及业务参数指纹保证一次写入。相同键的不同参数会被拒绝。业务写入必须全部使用提供的 SQLite 事务。远程 API、邮件、支付等外部副作用需要接收端自身的幂等机制，证据不明确时保持人工核查。

## es

Ejecuta el monitor privado junto al emisor. La base SQLite de destino opcional aporta respuestas fiables ligadas al ámbito autenticado, mensaje original e intento físico. Se abre en modo de solo lectura. El monitor incorpora respuestas terminales exactas e identificadores de registros persistentes. Los casos sin evidencia siguen pendientes de revisión.

1. Descomprime el SDK y ejecuta la demo. Recupera dos respuestas exactas, con una sola escritura de negocio. El intento sin evidencia sigue abierto.
2. Expón el [contrato de respuestas](#sqlite-receipt-contract) y usa ambas rutas reales. Si controlas el receptor, usa la [transacción protegida](#integration-code) para vincular el intento y el resultado en la misma escritura.
3. El monitor consulta cada 30 segundos. El servicio alojado opcional recibe estado, recuentos y latidos. Configura Slack o Discord y prueba 24 horas sin tarjeta antes de contratar. Renovación mensual de US$15 después de cualquier oferta inicial.

```sh
python3 -m a2a_crucible watch --recovery-demo --lang es
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --lang es
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --cloud --lang es
```

`hold_retries=True` impide otro envío de la misma operación registrada en ese diario, incluso si terminó. Consulta el resultado con una lectura autorizada de tu aplicación. Los intentos antiguos sin clave estable y los otros diarios necesitan revisión aparte.

execute_once protege las escrituras SQLite dentro de una transacción propia del receptor según ámbito autenticado, operación y parámetros. Rechaza parámetros diferentes con la misma clave. Para pagos, correos o APIs externas utiliza la idempotencia del destino. Los resultados ambiguos requieren investigación antes de repetir una acción.

## pt-BR

Execute o monitor privado junto ao remetente. A base SQLite de destino opcional contém recibos confiáveis ligados ao escopo autenticado, mensagem original e tentativa física. O monitor lê em modo somente leitura, incorpora recibos terminais exatos e identificadores persistentes de registros. Casos sem evidência continuam em revisão.

1. Extraia o SDK e execute a demonstração. Duas confirmações exatas são recuperadas, com uma gravação de negócio. A tentativa sem evidência continua em aberto.
2. Exponha o [contrato de recibos](#sqlite-receipt-contract) e informe os caminhos reais. Se você controla o receptor, utilize a [proteção transacional](#integration-code) para vincular resultado e tentativa na mesma gravação.
3. O monitor consulta a cada 30 segundos. O serviço hospedado opcional recebe estado, contagens e sinais de vida. Configure Slack ou Discord após iniciar a prévia de 24 horas sem cartão. Renovação de US$15/mês após qualquer oferta inicial.

```sh
python3 -m a2a_crucible watch --recovery-demo --lang pt-BR
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --lang pt-BR
python3 -m a2a_crucible watch --journal sender.sqlite --receipts-db receiver.sqlite --cloud --lang pt-BR
```

`hold_retries=True` impede novo envio da mesma operação já registrada nesse diário, mesmo se concluída. Consulte o resultado por uma leitura autorizada da aplicação. Tentativas antigas sem chave estável e diários diferentes precisam de revisão própria.

execute_once protege gravações SQLite na mesma transação do receptor, com escopo autenticado, operação e parâmetros. Parâmetros diferentes com a mesma chave são rejeitados. Pagamentos, e-mails e APIs externas precisam de idempotência própria do destino. Investigue resultados ambíguos antes de repetir a ação.

## Integration code

Opt in for a dedicated HTTPX AsyncClient (buffered SendMessage and GetTask). The binding header is an application-specific extension and must be explicitly supported by your trusted destination. Preserve the original business operation across retries. Use the authenticated scope at the receiver, not a value supplied by an untrusted header. Pass all material business parameters to the fingerprint; exclude ephemeral transport IDs.

```python
from a2a_crucible.sender_audit import SenderAudit

audit = SenderAudit(
    "sender.sqlite", scope="authenticated-sender",
    endpoint="https://your-agent.example/rpc",
    bind_attempt=True, hold_retries=True,
)
# Construct your dedicated httpx.AsyncClient(event_hooks=audit.hooks).
# Use the same opaque key for one business action.
# with audit.operation(operation_id):
#     await client.post(endpoint, json=send_message_request)
```

At a receiver you control, use the authenticated scope and actual original message ID from the request:

```python
import sqlite3
from contextlib import closing
from a2a_crucible.recovery import HEADER, decode_reference, execute_once

ref, operation_id = decode_reference(
    request.headers[HEADER],
    scope=authenticated_scope,
    message_id=original_message_id,
)

def apply(tx):
    # Use the supplied SQL transaction for every business write.
    # This synthetic example assumes "reservations" already exists.
    saved = tx.execute("INSERT INTO reservations(label) VALUES (?)", ("demo",))
    record_id = str(saved.lastrowid)
    return {"task": {"id": record_id, "status": {"state": "COMPLETED"}}}, record_id

with closing(sqlite3.connect("receiver.sqlite", timeout=5)) as db:
    result = execute_once(db, ref, operation_id, actual_business_parameters, apply)
# Return result.event through your own authenticated RPC response.
```

The helper owns BEGIN IMMEDIATE, commit and rollback. Use a pre-initialized private receiver database. The callback can use execute/executemany for SQL business statements. Do not introduce external effects or transaction boundaries. If the receiver commits successfully but its response is lost, the exact attempt binding and result survive together. A second authenticated physical attempt under the same stable operation and parameters reuses the committed result and saves its own binding. Use `hold_retries=True` for the sender unless your application explicitly supports replay and has tested its destination contract.

## SQLite receipt contract

Existing applications can expose a table or read-only view named `a2a_receipts_v1` with the following columns. Adapt only already-authoritative terminal receipts. The guard creates an indexed table with this schema automatically.

| Column | Requirement |
|---|---|
| scope | Authenticated sender / tenant / destination namespace |
| message_id | Original outbound message ID |
| attempt_id | Original physical attempt ID |
| operation_id | Stable business ID from the send, or empty string for a send without one |
| event | JSON with one terminal A2A task or direct message envelope |
| effect_id | Durable destination record ID, or NULL/empty when unknown |

Index the three physical attempt columns. Exactly one row for each original tuple. Never use grant, operation or task ID alone to infer the first attempt. The watcher prioritizes missing/pending observations, and scans completed attempts in bounded batches to add real destination IDs. It appends evidence idempotently to the sender journal and keeps conflicting observations for review. If the source is unavailable or ambiguous, the existing monitoring state alerts and unresolved attempts remain visible. Imported data may contain sensitive content; keep both files private. Aggregate cloud notifications contain no raw IDs or receipts.

[Real loopback HTTP integration test](https://github.com/szymonsheng2045/agent-cost-checks/blob/v0.6.0/tests/recovery_http.py) (in the source repository) · [Receipt recovery test](https://github.com/szymonsheng2045/agent-cost-checks/blob/main/examples/incidents/recover.py) · [Monitoring setup](WATCH.md#en)
