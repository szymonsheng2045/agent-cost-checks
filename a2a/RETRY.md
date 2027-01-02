# Evidence-bound retry review and business handoff

[English](#en) · [简体中文](#zh-cn) · [Español](#es) · [Português](#pt-br)

## en

**Start with the existing sender journal.** Turn on Business result verification and the authenticated read-only receiver endpoint. The watcher writes a private `sender.sqlite.handoff.json` after each check. Read it locally:

```sh
python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token
python3 -m a2a_crucible handoff --journal sender.sqlite --lang en
```

Use another terminal for the second command. Add `--json` for the review system. The report groups physical attempts by scope and stable business operation, includes local journal rows, distinguishes monitor and business owners, and gives a conservative recommendation.

- **Suppress** when the exact business effect is confirmed. Multiple effects or a prior effect that disappeared from the current view require review, even if a file has moved.
- **Hold** if the source, binding, proof or exact outcome is unknown, inconsistent or expired.
- **Conditional candidate** only while every prior attempt is covered by an exact, fresh receiver assertion. A candidate is a review result, and every result has `retry_authorized: false`. The sender's default guard still holds later dispatches. Your application must enforce its own atomic receiver-side fence or idempotency rule when deciding to dispatch.

### Record the exact request

```python
from a2a_crucible.journal import begin
from a2a_crucible.retry_decisions import request_binding

wire_bytes = b'{"invoice":7}'  # the actual bytes sent
binding = request_binding("invoice-api-v1", wire_bytes, "invoice-7")
ref = begin("sender.sqlite", "tenant", "physical-message",
            operation_id="invoice-7", retry_binding=binding)
# Commit the send before making the actual request with the same key and bytes.
```

The binding contains only three SHA-256 digests. Use the actual stable destination identity, actual wire bytes and exact receiver idempotency key. Supplying a binding enables the sender hold by default. Older journals still work and stay at Hold without this evidence.

### Publish receiver evidence

The existing read-only HTTPS endpoint supports a negotiated retry extension. Its authenticated caller can only read claims in allowed scopes. The receiver's application owns the assertion and must enforce the claimed behavior inside the same durable operation or transaction. Do not infer it from an HTTP status, an absent file, a cancellation request, or a provider name alone.

```python
from a2a_crucible.retry_decisions import claim
from a2a_crucible.receipt_endpoint import remember_retry
# Only after the receiver actually enforces the exact stable-key guarantee:
proof = claim(ref, "invoice-7", binding, "same_key_dedupe",
              "durable-proof-id", observed_at, guaranteed_until)
with receiver_db:
    remember_retry(receiver_db, proof)
```

`closed_no_effect` means the original physical attempt is durably fenced from a future effect **and** cannot have already committed one. `same_key_dedupe` means the receiver atomically enforces identical destination, payload and key during the stated validity window. `hold` explicitly withdraws permission-like evidence. Set observation and validity times in UTC Unix seconds. The watcher treats proofs as stale after five minutes at most; a shorter receiver deadline wins. Re-observe the real guarantee to renew it. Missing, inconsistent, future or older evidence cannot revive a candidate. A fresh authenticated read is only as trustworthy as the receiving system's actual guarantees. The watcher does not execute the retry or issue a new payment, reservation or email.

### Optional hosted handoff

In the hosted console, connect the monitor operator's Slack or Discord webhook first. Add a different optional destination for the business owner. Destination failures, reversals and duplicate business effects go to the business owner; missed heartbeats and transport or watcher problems go to the operator. Without a verified second destination, the operator receives all incident types. A refused business destination falls back to the verified operator. Role-specific recovery refers to that role's incidents; the other role may still have open issues.

The hosted console receives aggregate counts and generic categories, including Hold, Suppress and Conditional candidate, plus heartbeat and latest successful downstream observation. The detailed proof, request fingerprints and journal rows remain local. The local report may contain private identifiers and must be protected. Local webhook events include an owner category for routing in your own system. The business owner can use the hosted workflow number and event time to request the corresponding private handoff from the operator. No notification contains them. Configure each destination deliberately.

## zh-cn

开启“业务结果核验”和经过身份验证的接收端只读查询，继续使用现有发送账本。在另一个终端运行 `python3 -m a2a_crucible handoff --journal sender.sqlite --lang zh-CN`，即可查看本机交接清单和原始记录行号。

- 已确认实际业务结果时抑制重复执行。文件移走、历史结果消失或多个不同结果时保留待核实。
- 来源、请求绑定或证明缺失、冲突、过期时暂缓。
- 只有每一次原始尝试都有有效的接收端证明时，才给出有条件候选。所有结果的 `retry_authorized` 均为 false。A2A 不执行重试，默认发送守卫仍阻止再次发送。

发送前用上面的 `request_binding` 记录真实目标身份、实际请求字节、稳定幂等键的摘要。接收端只有在真正持久化关闭原尝试且确认没有业务结果，或在指定有效期内原子保证同键同内容去重时，才可发布 `closed_no_effect` 或 `same_key_dedupe`。普通超时、未找到文件、取消请求、HTTP 状态均不足以证明安全。证明最多有效五分钟，接收端更短的期限优先。实际发送必须由使用者的接收端守卫保证。

托管控制台先连接监控负责人 Slack 或 Discord，再选填另一通知地址给业务负责人。宕机、传输和监控故障交监控负责人，业务未确认、失败、逆转和重复业务结果交业务负责人。没有验证第二地址时全部通知监控负责人。业务地址拒绝消息时回退给已验证的监控负责人。控制台只接收汇总计数和类别，详细证明、账本行号、业务标识均保存在本机。

## es

Activa la verificación del resultado y una consulta autenticada de solo lectura del receptor. En otra terminal ejecuta `python3 -m a2a_crucible handoff --journal sender.sqlite --lang es`. Obtendrás las recomendaciones y las filas del diario local.

- **Evitar duplicado** cuando existe el efecto confirmado. Un efecto histórico que ya no aparece o varios efectos requieren revisión.
- **En espera** si falta la fuente, el vínculo exacto o la prueba, o si hay conflictos o caducidad.
- **Candidato condicional** solo cuando todas las tentativas anteriores tienen una prueba vigente y exacta del receptor. `retry_authorized` siempre es false. El guardián de envío sigue bloqueando un nuevo despacho. A2A nunca ejecuta reintentos.

Registra antes de enviar el destino, los bytes reales y la clave idempotente estable con `request_binding`. El receptor solo puede emitir `closed_no_effect` tras cerrar de forma duradera la tentativa y verificar que nunca produjo un efecto, o `same_key_dedupe` cuando aplica una garantía atómica de la misma clave y petición durante la ventana declarada. Una ausencia de archivo o un timeout no acredita estas condiciones. La prueba caduca en cinco minutos como máximo, o antes si vence la garantía.

En la consola alojada conecta primero el webhook del responsable del monitor. Puedes añadir otro destino para el responsable del negocio. Las alertas de latido y transporte van al monitor, las de resultado al negocio. Sin segundo destino verificado, todo va al monitor; un rechazo del destino de negocio activa esa vía alternativa. La nube recibe recuentos agregados, las pruebas y el diario se quedan en el equipo.

## pt-br

Ative a verificação do resultado e a consulta autenticada de somente leitura do receptor. Em outro terminal execute `python3 -m a2a_crucible handoff --journal sender.sqlite --lang pt-BR` para consultar recomendações e linhas do diário local.

- **Evitar duplicidade** quando o efeito está confirmado. Um efeito histórico que desapareceu ou vários efeitos exige revisão.
- **Aguardar** se a fonte, o vínculo exato ou a prova estiver ausente, inconsistente ou expirada.
- **Candidato condicional** somente se todas as tentativas anteriores tiverem prova exata e vigente do receptor. `retry_authorized` sempre é false. O controle de envio continua bloqueando outro despacho. A2A nunca executa uma nova tentativa.

Antes do envio, registre o destino, os bytes reais e a chave idempotente estável com `request_binding`. O receptor só pode afirmar `closed_no_effect` quando fecha a tentativa de forma durável e garante que nenhum efeito foi gravado, ou `same_key_dedupe` quando aplica atomicamente a mesma chave e solicitação durante o prazo declarado. Arquivo ausente e timeout não provam essas condições. A prova vence em até cinco minutos ou antes, se a garantia vencer.

Na console hospedada, conecte primeiro o webhook do responsável pelo monitor. Opcionalmente conecte outro destino para o responsável pelo negócio. Falhas de sinal e transporte vão ao monitor, exceções do resultado vão ao negócio. Sem um segundo destino verificado, o monitor recebe tudo; uma rejeição do destino de negócio ativa o caminho alternativo. A nuvem recebe contagens agregadas. As provas e o diário detalhado permanecem no dispositivo.
