# Recover exact receipts from a remote read-only API (v0.9.0)

[Retry review and optional business-owner handoff · English / 简体中文 / Español / Português](RETRY.md)

[Separate business-result verification and live provider checks](BUSINESS.md).

## en

1. [Download the sender ZIP](https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.9.0/a2a-crucible-sender.zip). Run the existing recovery demo, then record real sends using [HTTPX or your own integration](HTTPX.md).
2. Configure an authenticated HTTPS endpoint you control. Return exact terminal evidence linked to the original attempt. The reference implementation below provides a small read-only WSGI application; your application owns the mapping and provider reads.
3. Put its reader token in a private file (mode 0600). Replace the example URL and file path in the copied command. Use `--cloud` after pairing for hosted heartbeat and alerts. The hosted system receives only counts and health.

    python3 -m a2a_crucible watch --recovery-demo
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud

If no exact receipt is available the attempt remains open. Repeated business actions can be detected by their distinct durable effect IDs. The monitor never retries a payment, sends an email or performs another business write.

## zh-CN

1. 下载 ZIP、解压，运行恢复示例，然后用 [HTTPX 或自有集成](HTTPX.md#zh-cn) 记录真实发送。
2. 在你控制的系统里配置 HTTPS 只读回执接口，返回与原始物理尝试精确绑定的终态证据。下方提供只读 WSGI 示例与支付和邮件的证据适配器，发送与供应商记录的关联由应用保存。
3. 将读取令牌保存在权限为 600 的文件，替换示例网址和文件路径。完成托管配对后加上 `--cloud`，云端只接收计数、心跳及健康状态。

    python3 -m a2a_crucible watch --recovery-demo --lang zh-CN
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --lang zh-CN
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --lang zh-CN

查不到、退款状态不明确、邮件仅被接受或返回证据冲突时继续待核。同一业务请求产生多个不同的持久化执行 ID 会触发检查。真实业务重试前继续保留发送端保护及目标服务自身的幂等机制。监控程序不重发 API、不付款、不发邮件。

## es

1. Descarga el ZIP, prueba la demostración e integra el registro de envíos con [HTTPX o tu propio cliente](HTTPX.md#es).
2. Configura un endpoint HTTPS de solo lectura bajo tu control. La aplicación conserva la relación exacta entre intento original y registro del proveedor. El ejemplo WSGI y los adaptadores de evidencia están abajo.
3. Guarda el token de lectura en un archivo privado (modo 0600). Sustituye la URL y la ruta. Añade `--cloud` después de vincular la monitorización alojada. Solo se envían recuentos, estado y latidos al servicio.

    python3 -m a2a_crucible watch --recovery-demo --lang es
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --lang es
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --lang es

Los intentos sin evidencia exacta siguen abiertos. Identificadores persistentes distintos en una operación indican posibles efectos duplicados. Un pago confirmado requiere identidad, importe, moneda, período y estado. Un correo aceptado puede seguir pendiente. El monitor nunca repite una acción de negocio. Conserva la idempotencia del proveedor.

## pt-BR

1. Baixe o ZIP, execute a demonstração e registre os envios com [HTTPX ou seu próprio cliente](HTTPX.md#pt-br).
2. Configure um endpoint HTTPS somente leitura sob seu controle. Sua aplicação guarda o vínculo exato entre tentativa original e registro do provedor. Veja abaixo o exemplo WSGI e os adaptadores.
3. Salve o token de leitura em um arquivo privado (modo 0600). Substitua a URL e o caminho do arquivo. Adicione `--cloud` depois de vincular o monitoramento hospedado. O serviço recebe apenas contagens, estado e batimentos.

    python3 -m a2a_crucible watch --recovery-demo --lang pt-BR
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --lang pt-BR
    python3 -m a2a_crucible watch --journal sender.sqlite --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --lang pt-BR

Tentativas sem evidência exata continuam abertas. Identificadores persistentes diferentes para a mesma operação indicam possíveis efeitos duplicados. Confirme identidade, valor, moeda, período e status de pagamento. Um e-mail aceito pode estar pendente. O monitor nunca repete uma ação de negócio. Mantenha a idempotência do provedor.

## Receiver contract

The request is HTTPS GET /receipts?keys=hex1,hex2 with Authorization: Bearer TOKEN. For a private trusted CA, add --receipt-ca-file path/to/ca.pem. Hostname and certificate validation remain required. The client uses verified TLS and a single configured host, follows no redirects and sends up to 24 SHA-256 keys per tick (16 open cases plus eight past sends). A key is the UTF-8 JSON canonical array of authenticated scope, original message ID, exact attempt ID and operation ID; use lookup_key. Private high-entropy physical attempt IDs and genuine reader authorization are necessary. Scope the token to the tenant and endpoint. A successful response is:

    {"complete":true,"receipts":[]}

Return HTTP 200, application/json, and Cache-Control: no-store. A complete empty result means there is no exact terminal evidence available. It cannot prove that there was no write. Incomplete or invalid responses, 401/403/429, other non-200 statuses and TLS errors mark the source unavailable. An endpoint should serve the authenticated scope only, and deliberately omit unconfirmed results. Store provider credentials separately at the destination. Log counts only, with no raw tokens or receipt rows.

For each known receipt return the fields built by wire_receipt. These hold the lookup key, the exact bound scope/messageId/attemptId/operationId, a minimal terminal event and an optional durable effect ID. The client rejects duplicated keys, extra results, mismatched bindings and non-terminal events. A response with invalid evidence is rejected as a whole.

### Minimal Python receiver

    import sqlite3
    from a2a_crucible.receipt_endpoint import init_storage, remember, application
    from a2a_crucible.remote_receipts import wire_receipt

    with sqlite3.connect("receipts.sqlite") as db:
        init_storage(db)

    # Authenticate the sender and its scope. Keep the specific physical attempt.
    # After verifying the original durable result in your app:
    evidence = wire_receipt(ref, operation_id,
        {"task": {"id": saved_result_id, "status": {"state": "COMPLETED"}}},
        saved_effect_id)
    with sqlite3.connect("receipts.sqlite") as db:
        remember(db, evidence)

    # Serve via your HTTPS WSGI server at /receipts. Restrict the credential scope.
    app = application("receipts.sqlite", {"authenticated-tenant"}, reader_token)

Initialize the receipt table at deployment before starting the watcher with init_storage. The sample preserves the original app result, permits only a one-way exact effect-ID enrichment, and reads the database with query_only and mode=ro. Integrate the provider read into your application so that new exact terminal results get saved without requiring manual intervention. Do not manufacture a binding from a merchant order reference, email address, amount or similar-looking task ID.

## App receipt vs business effect

A gateway can prove it saved a task while the external business effect remains unknown. Return the exact app event using wire_receipt(..., effect=None). The watcher recovers the app receipt; this alone gives no business effect evidence. Later, after you verify the provider artifact for that same physical attempt, call provider_evidence.attach_effect(app_receipt, provider_receipt) and remember the enriched result. The original app task ID is preserved. A conflicting nonempty effect ID or changed app result is rejected. The report's with_effect_ids count measures groups with observed effect evidence; a recovered task or zero duplicate flags does not prove all business effects are known. Always hold unverified retries.

## Payment and email providers

Use provider_evidence.waffo, stripe and resend with the exact caller-owned attempt reference, stable business operation, saved provider identifiers/expected parameters, and a response from the provider's authenticated read API. The projections return a minimal terminal wire receipt or None. Store returned receipts via remember. The projections perform no network writes and no settlement calculation. The optional provider_reader.stripe_status and resend_status helpers fetch only the exact saved artifact via authenticated GET. For Waffo use the [official SDK query example](../examples/waffo-payment-read.cjs) with your own securely stored merchant signing credential. Schedule these reads in your application and store new verified evidence using remember.

- [Waffo payment query](https://docs.waffo.ai/api-reference/endpoints/graphql/orders-and-payments) uses payment(id). Request id, orderId, orderMerchantExternalId, status, refundStatus, periodNumber and snapshotAmountDetails { total currency }. Use the provider's official signed GraphQL client in the correct test or live environment. Require the exact saved payment ID, order ID, external order reference, period, currency, total, succeeded and refundStatus none. A different renewal period needs a separate business operation. Refunds require their own verification and reconciliation. A successful charge does not prove fulfillment.
- [Stripe PaymentIntent retrieval](https://docs.stripe.com/api/payment_intents/retrieve) uses GET /v1/payment_intents/{id}. The adapter validates exact ID, environment, expected minor-unit received amount, currency, succeeded state and actual latest charge ID. Refunds and settlement need separate queries.
- [Resend retrieve email](https://resend.com/docs/api-reference/emails/retrieve-email) uses GET /emails/{email_id}. The adapter accepts delivered only for the saved provider ID. Provider acceptance, delay, bounce or missing evidence do not prove delivery. Delivery is mail-server delivery, with no assertion of human readership.

Keep provider-native idempotency enabled where available. [Stripe](https://docs.stripe.com/api/idempotent_requests) and [Resend](https://resend.com/docs/dashboard/emails/idempotency-keys) document idempotency windows. Use operation_key(scope, operation) only in a provider-supported idempotency mechanism; persist and compare the business payload fingerprint separately. A timeout or an expired idempotency window never authorizes another write. When a response is lost before the provider artifact ID is saved, exact recovery requires additional authenticated provider evidence that binds that particular attempt. Preserve uncertainty otherwise.

## Reproduce

    python3 -m unittest discover -s tests -p test_remote_receipts.py -v

The local test uses an actual TLS endpoint, an authenticated GET-only receipt service, a real loopback business API writing SQLite, two distinct writes under one business operation, an unavailable-source interval and an otherwise unknown attempt. A local SMTP receiver saves two actual messages bearing the same Message-ID, disconnects before acknowledging either and allows two exact receipts to be recovered. The duplicate-effect alert still fires. The heartbeat contains only counts and health. Waffo production transactions are unnecessary: a separate A2A sandbox API read confirmed a prior successful USD 9 first-period charge with refundStatus none. Payment projection tests use synthetic redacted IDs; Stripe and Resend use synthetic status responses. No new money movement, no external email, no model call.

[Try the browser tool and optional hosted monitor](https://a2a-crucible.xyz/a2a-receipt-monitor/). Local CLI and integration are free. After a 24-hour no-card preview, the optional hosted service is USD 15/month after any introductory offer.
