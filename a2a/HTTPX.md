# A2A Crucible · HTTPX

[Receipt monitoring](WATCH.md#en) · [持续对账与告警](WATCH.md#zh-cn) · [Alertas de conciliación](WATCH.md#es) · [Alertas de conciliação](WATCH.md#pt-br)

Try a delayed reply offline with `python3 check.py watch --demo` from source or `python3 -m a2a_crucible watch --demo` after extracting the sender ZIP. For ongoing checks keep `python3 -m a2a_crucible watch --journal sender.sqlite` running next to the recorder. Linux/macOS, Python 3.9+. Local output by default. [Share an optional field result](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml) without uploading data.

[English](#en) · [简体中文](#zh-cn) · [Español](#es) · [Português (Brasil)](#pt-br)

[ZIP · v0.8.0](https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.8.0/a2a-crucible-sender.zip) · [ADK](https://github.com/szymonsheng2045/agent-cost-checks/blob/v0.5.0/examples/adk/automatic.py) · [HTTPX event hooks](https://www.python-httpx.org/advanced/event-hooks/)

[Optional exact receipt binding and repeat-dispatch protection / 自动恢复与防重复 / Recuperación / Recuperação](RECOVERY.md)

## en

[Try the example without code](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts)

1. Unzip the sender ZIP into your project. Keep the a2a_crucible directory intact. Use a dedicated HTTPX AsyncClient for one trusted agent, tenant and sender. See the [shared example](#python). Choose an existing private directory for the database. Python 3.11 and HTTPX 0.29.0 were tested.
2. Pass event_hooks=audit.hooks when constructing the client. Wrap one authorized action in audit.operation(key). Keep the same opaque key across caller retries. Independent actions need different keys. No stable key? Omit the wrapper and set require_operations=False for attempt coverage only. Never infer identity from prompts or sessions.
3. Run the [local command](#cli) with --lang en for text or omit --lang for JSON. Exit 0 means matched, 1 needs review, 2 means invalid input. Hold on errors. Do not authorize retries or reversals from a report.

Only buffered A2A 1.0 JSON-RPC SendMessage and GetTask are supported. Other POSTs on this client are blocked. An initial database failure blocks sending. Failed receipt storage preserves the response and leaves a gap. A genuine HTTP failure still propagates. A successful read can update one previously linked task. A lost first ID requires independent destination evidence. No automatic retries, remote lookups or payment inference. Logs contain identifiers. Keep them private.

## zh-CN

[免代码体验](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts-zh-CN)

1. 解压上面的 ZIP，把完整的 a2a_crucible 目录放入项目。为同一代理、租户和发送人准备专用的 HTTPX 异步客户端。参考[代码](#python)，在已有的私有目录中保存数据库。实测环境为 Python 3.11 和 HTTPX 0.29.0。
2. 创建客户端时加入 event_hooks=audit.hooks。用 audit.operation(key) 包住一次授权操作。重试沿用原来的业务键，独立操作使用新键。没有稳定业务键时，可省略包裹并设 require_operations=False，仅核对发送和回执。不要按文本或会话猜测业务归属。
3. [本地命令](#cli)加 --lang zh-CN 输出中文，省略语言参数输出 JSON。退出码 0 表示已匹配，1 表示待核实，2 表示输入无效。出错时暂停核查，不要根据报告自动重发或冲正。

仅支持 A2A 1.0 非流式 JSON-RPC 的 SendMessage 和 GetTask。专用客户端会拒绝其他 POST。发送记录写入失败时停止发送。事后回执保存失败仍会保留服务端响应，账本留下待核实记录。原有 HTTP 错误照常返回。后续读取只能更新已唯一关联的任务。首次任务编号丢失时需另向接收端核实。工具不会自行请求、重试或判断扣费。账本含标识符，请妥善保管。

## es

[Probar sin código](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts-es)

1. Descomprime el ZIP en el proyecto y conserva la carpeta a2a_crucible completa. Dedica un AsyncClient de HTTPX a un agente, un inquilino y un emisor. Usa una carpeta privada existente para la base de datos. Consulta el [ejemplo](#python). Probado con Python 3.11 y HTTPX 0.29.0.
2. Añade event_hooks=audit.hooks al crear el cliente. Envuelve una acción autorizada con audit.operation(key). Reutiliza su clave en los reintentos y asigna otra a cada acción independiente. Sin una clave estable, omite el bloque y usa require_operations=False para verificar solo los intentos. No deduzcas la clave del texto ni de la sesión.
3. Usa el [comando local](#cli) con --lang es para texto o sin --lang para JSON. El código 0 indica coincidencia, 1 requiere revisión y 2 indica datos no válidos. Detente ante errores. El informe no autoriza reintentos ni reversiones.

Solo admite SendMessage y GetTask de JSON-RPC A2A 1.0 sin transmisión continua. Bloquea otros POST en este cliente. Si falla el registro inicial, no se envía la solicitud. Si falla el registro posterior, se conserva la respuesta y queda un envío pendiente. Los errores HTTP se propagan. Una consulta solo actualiza una tarea vinculada sin ambigüedad. Si falta el primer ID, comprueba el destino. No realiza consultas ni reintentos por sí solo y no confirma cobros. Protege la base de datos, que contiene identificadores.

## pt-BR

[Testar sem código](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#receipts-pt-BR)

1. Extraia o ZIP no projeto e mantenha a pasta a2a_crucible completa. Use um AsyncClient do HTTPX exclusivo para um agente, um locatário e um remetente. Escolha um diretório privado existente para o banco de dados. Veja o [exemplo](#python). Testado com Python 3.11 e HTTPX 0.29.0.
2. Inclua event_hooks=audit.hooks ao criar o cliente. Envolva cada ação autorizada em audit.operation(key). Reutilize a chave nas novas tentativas e use outra para cada ação independente. Sem uma chave estável, omita o bloco e use require_operations=False para conferir apenas tentativas. Não deduza a chave pelo texto nem pela sessão.
3. Use o [comando local](#cli) com --lang pt-BR para texto ou sem --lang para JSON. O código 0 indica conciliação, 1 exige revisão e 2 indica dados inválidos. Pare em caso de erro. O relatório não autoriza novos envios nem estornos.

Somente SendMessage e GetTask do JSON-RPC A2A 1.0 sem streaming. Outros POSTs são bloqueados nesse cliente. Se a gravação inicial falhar, o envio é interrompido. Se a gravação da resposta falhar, a resposta é preservada e o envio fica pendente. Erros HTTP continuam visíveis. Uma consulta só atualiza uma tarefa já vinculada sem ambiguidade. Se faltar o primeiro ID, confira o destino. Não há consultas ou reenvios automáticos nem confirmação de cobrança. Proteja o banco de dados, que contém identificadores.

## Python

```python
import httpx
from a2a_crucible.sender_audit import SenderAudit

audit = SenderAudit("sender.sqlite", scope="agent1/tenant1/sender1",
                    endpoint="https://peer.invalid/rpc", require_operations=True)

async def process(job, run_existing_action):
    async with httpx.AsyncClient(event_hooks=audit.hooks) as client:
        with audit.operation(job.stable_action_key):
            return await run_existing_action(client, job)
```

## CLI

```sh
python3 -m a2a_crucible reconcile --journal sender.sqlite --require-operations
python3 -m a2a_crucible reconcile --journal sender.sqlite --lang zh-CN
python3 -m a2a_crucible reconcile --journal sender.sqlite --lang es
python3 -m a2a_crucible reconcile --journal sender.sqlite --lang pt-BR
```

## Integration boundaries

- Replace the example endpoint with the exact trusted RPC URL. If requests include params.tenant, supply the matching tenant argument. The caller must assign distinct stable scopes to distinct authenticated identities and destinations. Use a dedicated database per trust boundary. Never accept a database path or operation key from untrusted prompt content.
- Keep the existing client settings, credentials and timeouts. If using other hooks, run the audit request hook last and the response hook first. Use a fresh request per send. Disable redirects. Use a separate client for streaming, other methods or other destinations. No global patching. Internal transport retries are invisible. The pre-send row records an attempt, not proof of delivery.
- The recorder sees buffered JSON in memory and stores only IDs, state and correlation metadata. It never forwards the caller key or adds headers. Use opaque IDs. The CLI reads the complete database. The async method await audit.report() reads only the configured scope. Both require a complete snapshot within 8 MiB and 50,000 rows. Keep complete attempt groups when rotating. SQLite JSON functions are required for scoped reports and GetTask association.
- Existing GetTask reads can add observations only for a known task ID with a unique linked attempt in this scope. A timeout, missing response, invalid RPC ID or unrecognized response leaves the send unresolved. Check destination evidence independently. Never add a fabricated receipt. No automatic effectId capture.
- From the source checkout, use python3 check.py instead of python3 -m a2a_crucible. Build the ZIP with python3 make_bundle.py in a clean checkout. See the versioned [ADK experiment](https://github.com/szymonsheng2045/agent-cost-checks/tree/v0.5.0/examples/adk) for the mock and optional dependencies.
