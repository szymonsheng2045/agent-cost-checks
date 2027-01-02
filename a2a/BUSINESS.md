# Verify downstream business outcomes · v0.9.0

[Retry review and optional business-owner handoff · English / 简体中文 / Español / Português](RETRY.md)

[Download Python ZIP](https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.9.0/a2a-crucible-sender.zip) · [Browser setup](https://a2a-crucible.xyz/a2a-receipt-monitor/) · [HTTPS receipt integration](REMOTE.md)

## en

Use this mode for a journal dedicated to actions that promise a durable outcome, such as an export, a charge or mail delivery. It checks each physical attempt independently. A completed gateway task can clear the missing-receipt alert while its business outcome remains unconfirmed. Keep operationId stable across retries, and preserve the exact physical attempt binding.

1. Run the free local demo. The gateway replies, then a real local file is verified; a second distinct output triggers a duplicate-effect incident.
2. Record your real sends with journal.begin(..., operation_id=...) and read exact destination evidence using your own authenticated endpoint. Select Business result verification in the web setup or add --business. For a receiver already returning validated effectId values, the existing receipt source works immediately.
3. Optional hosted heartbeat: create a 24-hour no-card workspace, save its owner key, select a workflow and copy the initial pairing command. Paste the distinct sender key at the terminal prompt. Wait for the actual first heartbeat and the terminal confirmation that the sender key was saved locally before dismissing the pairing key. Restart without --pair. Select Slack or Discord and send a test notification. US$9 first month during the introductory period for eligible new subscribers, then US$15/month.

    python3 -m a2a_crucible watch --business-demo
    python3 -m a2a_crucible watch --journal sender.sqlite --business
    python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token
    python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --pair

Replace the example address and paths. Keep the reader token file mode 0600. The monitor only reads and records evidence. It never dispatches or retries a business action.

## zh-CN

将承诺真实持久化结果的业务放在专用账本，例如文件交付、支付与邮件投递。网关回执与业务效果独立核验。网关任务已完成时，下游仍可能待核。务必在发送时使用稳定的 operationId，同一业务重试复用该 ID，保存每次物理尝试的准确绑定。

1. 免费运行本地业务示例。网关回执先恢复，真实文件校验通过后业务告警解除；重复执行生成两份不同结果时告警。
2. 连接真实发送账本，启用“核验下游业务结果”或加 --business。现有返回经过验证的 effectId 的回执读取接口可直接使用。
3. 托管试用可选。24 小时无需绑卡。保存工作区密钥，复制首次配对命令，终端提示时粘贴发送端密钥；等待实际首次心跳，并确认终端已显示心跳已接收、密钥已保存在本机。此后重启省略 --pair。设置 Slack 或 Discord 并发送测试通知。符合首期优惠条件的用户首月 9 美元，之后每月 15 美元。

    python3 -m a2a_crucible watch --business-demo --lang zh-CN
    python3 -m a2a_crucible watch --journal sender.sqlite --business --lang zh-CN
    python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --lang zh-CN
    python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --pair --lang zh-CN

替换示例地址和文件路径。读取令牌文件权限设为 600。系统只读核验并记录证据，不自动重发业务。

## es

Utiliza un diario dedicado a operaciones que requieren un resultado persistente como archivos, pagos o entrega de correo. El recibo del gateway y el resultado final se comprueban por separado. Mantén operationId estable y guarda el vínculo de cada intento físico.

1. Ejecuta la demostración local gratuita: recibo confirmado, archivo verificado y alerta por dos resultados distintos.
2. Registra tus envíos reales con operationId y activa --business. Los endpoints existentes que devuelven effectId verificados siguen funcionando.
3. La prueba alojada opcional dura 24 horas sin tarjeta. Guarda la clave de acceso, copia el comando inicial y pega la clave de emisor cuando se solicite. Espera el latido real y confirma que el terminal guardó la clave; reinicia sin --pair. Configura Slack o Discord. La oferta para nuevos suscriptores elegibles es US$9 el primer mes y después US$15 mensuales.

    python3 -m a2a_crucible watch --business-demo --lang es
    python3 -m a2a_crucible watch --journal sender.sqlite --business --lang es
    python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --pair --lang es

Sustituye la URL y las rutas. Protege el archivo del token (0600). El monitor nunca repite una acción de negocio.

## pt-BR

Use um diário dedicado a operações que exigem resultado persistente, como arquivo, pagamento ou entrega de e-mail. O recibo do gateway e o resultado final são verificados separadamente. Mantenha operationId estável e o vínculo de cada tentativa física.

1. Execute a demonstração local gratuita: recibo confirmado, arquivo verificado e aviso de dois efeitos distintos.
2. Registre envios reais com operationId e ative --business. Endpoints existentes com effectId verificado continuam funcionando.
3. A prévia hospedada opcional dura 24 horas sem cartão. Guarde a chave de acesso, copie o comando inicial e cole a chave do remetente no terminal. Aguarde o primeiro batimento e confirme que o terminal salvou a chave; reinicie sem --pair. Configure Slack ou Discord. A oferta para novos assinantes elegíveis é US$9 no primeiro mês e depois US$15 mensais.

    python3 -m a2a_crucible watch --business-demo --lang pt-BR
    python3 -m a2a_crucible watch --journal sender.sqlite --business --lang pt-BR
    python3 -m a2a_crucible watch --journal sender.sqlite --business --receipt-url https://your-agent.example/receipts --receipt-token-file receipt-reader.token --cloud --pair --lang pt-BR

Substitua a URL e os caminhos. Proteja o arquivo do token (0600). O monitor nunca repete uma ação de negócio.

## Separate result status

Confirmed requires a durable identifier for the verified intended result. Pending or unknown means the downstream outcome is unconfirmed. Failed means the destination reported a failure or the expected content did not match. Reversed means the identified execution was reversed by the destination. Unavailable means a query failed, returned ambiguous or stale evidence, or could no longer verify its prior observation. Previously verified failure/reversal remains an incident until actual confirmation. The sender checks distinct effect IDs under each stable operation and detects an effect reused across independent operations. A failed or unconfirmed request is never authorization for a replacement.

The original A2A journal stays unchanged. Older exact effectId receipts are trusted as historical business evidence in this opt-in mode. Explicitly checked remote outcomes use observedAt and default to one-hour maximum age; change with --business-max-age. The normal grace is also used for missing business results, or choose --business-grace N. Failure, reversal and unavailable findings trigger review immediately. The lookup rotates through outstanding and historical attempts in bounded batches, including across fresh --once processes. This can introduce delay for large journals; a late or failed source must never be mistaken for complete coverage. The mode is intended for journals dedicated to durable effects. Jobs without a stable operationId are flagged, even when a receipt exists.

## Receiver-side live verification

Use the v0.9.0 helpers from your own authenticated app. Persist the original physical binding at dispatch or when the provider returns its exact artifact identity. A lookup by guessed business number or filename alone is insufficient.

    import sqlite3
    from a2a_crucible.receipt_endpoint import init_storage, remember, register_check, application
    from a2a_crucible.provider_reader import make_resolver
    from a2a_crucible.remote_receipts import wire_receipt

    with sqlite3.connect("receipts.sqlite") as db:
        init_storage(db)
        remember(db, wire_receipt(ref, operation_id, original_gateway_task))
        register_check(db, ref, operation_id, "file", {
            "id": saved_artifact_id, "path": saved_relative_path,
            "size": expected_byte_count, "sha256": expected_sha256
        })

    app = application("receipts.sqlite", {"authenticated-tenant"}, reader_token,
                      resolver=make_resolver(file_root="/path/to/owned/exports"))

Deploy under verified HTTPS. The file verifier reads regular files below the trusted root, checks expected size and SHA-256, rejects links and path traversal, and defaults to 64 MiB per file. No file content goes to the monitor or to the cloud. Keep the saved artifact ID distinct for each actual writing effect. Store the authenticated binding and expected bytes in your application before acknowledging delivery. The register_check row is immutable; use the original physical attempt and its results.

For direct provider reads, pass stripe_token or resend_token as a private credential-file path to make_resolver and save the exact provider identity and expected values described in [the provider guide](REMOTE.md). Stripe checks both the PaymentIntent and its exact captured charge, including amount_refunded. Waffo uses the authenticated payment object (including exact order, period, amount, currency and refundStatus); pass a waffo_reader callback that uses the official signed SDK [read example](../examples/waffo-payment-read.cjs). One-time payment periodNumber can be null if explicitly stored in the binding. Resend only confirms delivered, and explicitly failed or bounced records are flagged. Other provider states are conservative. Confirmed payment alone still does not establish product fulfillment.

If you already poll the provider, use business_outcomes.outcome and receipt_endpoint.remember_outcome to persist the exact status. Newer observations may show failure or reversal. Do not manufacture an effect ID from a gateway task ID, payment merchant reference, SMTP Message-ID or file name.

The endpoint returns normal exact receipts to old clients. In opt-in business mode it additionally accepts X-A2A-Business-Evidence: 1 and returns business records with exact key, scope, messageId, attemptId, operationId, status, effectId and observedAt. The watcher verifies the full binding, rejects unexpected/duplicate keys and stale/conflicting observations, and preserves previous effect evidence. Live checks use at most eight exact keys per batch with four concurrent reads. The app's own credentials never leave the destination. HTTP errors stay unknown/unavailable.

## Reproduce

    python3 -m unittest discover -s tests -p test_business.py -v

The tests include Mikhail's 8/9/17-send regression (fresh scheduled processes), a real authenticated TLS endpoint, actual file bytes missing/corrupted/restored, distinct and reused effects, exact provider status fixtures, and aggregate-only hosted heartbeat payloads. A separate [Prefect example](../examples/prefect-artifact/) runs the real orchestration SDK and a local TLS file-verification endpoint. It uses synthetic data and no new payment or external mail.

The optional hosted monitor receives aggregate counts, health and the latest positive remote downstream observation timestamp when available. The console displays that timestamp separately from the most recent heartbeat. A missing or failed effect or disconnected reader does not advance it; the timestamp covers the latest positive observation for any checked effect. The free CLI retains the anonymous aggregate summary and local receipt ledger. [Share field feedback](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml) using descriptions of your workflow, separate outcome alert needs, setup friction and what would justify sustained monitoring. Keep production logs, IDs and credentials private.
