# A2A receipt monitor · v0.4.0

[English](#en) · [简体中文](#zh-cn) · [Español](#es) · [Português (Brasil)](#pt-br)

[ZIP](https://github.com/szymonsheng2045/agent-cost-checks/releases/download/v0.4.0/a2a-crucible-sender.zip) · [Linux service](#systemd) · [JSON](#contract) · [GitHub feedback](https://github.com/szymonsheng2045/agent-cost-checks/issues/new?template=monitor.yml)

## en

[Configure locally](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#watch). Unzip in your project on Linux or macOS with Python 3.9+. In the directory containing a2a_crucible run the first command offline. A simulated send triggers one alert at 60 seconds, no repeat at 90 and one closure at 120. For live data, [connect the HTTPX sender](HTTPX.md#en) first. Start the second command beside its private sender.sqlite. Keep that process running or use the service below.

```sh
python3 -m a2a_crucible watch --demo
python3 -m a2a_crucible watch --journal sender.sqlite
```

Checks every 30 seconds. Missing replies and pending tasks share five minutes from first observation. Other findings alert immediately on detection. Local JSON by default. For HTTPS set A2A_ALERT_URL in your secret store, test with `python3 -m a2a_crucible watch --test-webhook`, then add `--webhook` to the second command. No automatic resend, polling of peers or proof of billing. Watch the process independently. A stopped process cannot alert. Never edit or truncate the journal. At 50,000 rows or 8 MiB plan a new journal for independent work before reaching either limit. Keep old work and late receipts together. If delivery fails, retain the original destination and state for retries.

## zh-CN

[生成命令](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#watch-zh-CN)。在 Linux 或 macOS 上将 ZIP 解压到项目目录，用 Python 3.9 以上版本在 a2a_crucible 的上级目录运行第一行。离线模拟第 60 秒告警、第 90 秒去重、第 120 秒解除。实际使用先[接入 HTTPX 记录器](HTTPX.md#zh-cn)，在私有账本 sender.sqlite 旁运行第二行，保持进程常驻或用下方 Linux 服务。

```sh
python3 -m a2a_crucible watch --demo --lang zh-CN
python3 -m a2a_crucible watch --journal sender.sqlite --lang zh-CN
```

每 30 秒读取一次，缺回执和处理中共用从首次发现起的 5 分钟宽限期。其他异常发现即报。默认仅在本机输出 JSON。如需通知，在密钥管理器中设 A2A_ALERT_URL，先运行 `python3 -m a2a_crucible watch --test-webhook --lang zh-CN`，再在第二行末尾加 `--webhook`。不会重发业务、轮询对端或认定已扣费。进程停机无法自报，请另设存活检查。账本只追加，接近 5 万行或 8 MiB 前将独立新业务写入新账本，旧任务和迟到回执仍保留在原账本。通知失败请保留原地址和状态以便重试。

## es

[Preparar comandos](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#watch-es). Descomprime el ZIP en tu proyecto en Linux o macOS con Python 3.9 o superior. Desde la carpeta que contiene a2a_crucible, ejecuta la primera línea sin conexión. Simula un aviso a los 60 segundos, silencio a los 90 y cierre a los 120. Para usar datos propios, [conecta HTTPX](HTTPX.md#es) y ejecuta la segunda línea junto al registro privado sender.sqlite. Deja el proceso activo o usa el servicio de Linux.

```sh
python3 -m a2a_crucible watch --demo --lang es
python3 -m a2a_crucible watch --journal sender.sqlite --lang es
```

Comprueba cada 30 segundos. Los envíos sin respuesta y las tareas pendientes comparten cinco minutos desde la primera observación. Las demás incidencias se notifican al detectarse. Salida JSON local. Para HTTPS, guarda A2A_ALERT_URL como secreto, prueba con `python3 -m a2a_crucible watch --test-webhook --lang es` y añade `--webhook` a la segunda línea. No reenvía tareas, consulta al receptor ni confirma cobros. Supervisa el proceso por separado. Si se detiene, no puede avisar. No alteres el historial. Antes de alcanzar 50 000 filas u 8 MiB, abre otro registro para trabajos independientes. Mantén las respuestas tardías en el original. Para reintentar avisos, conserva el destino y el estado originales.

## pt-BR

[Preparar comandos](https://a2a-crucible.xyz/a2a-agent-compatibility-checker/#watch-pt-BR). Descompacte o ZIP no projeto em Linux ou macOS com Python 3.9 ou superior. Na pasta que contém a2a_crucible, execute a primeira linha sem conexão. O exemplo simula um alerta aos 60 segundos, silêncio aos 90 e encerramento aos 120. Para usar dados próprios, [conecte o HTTPX](HTTPX.md#pt-br) e execute a segunda linha ao lado do registro privado sender.sqlite. Mantenha o processo ativo ou use o serviço Linux.

```sh
python3 -m a2a_crucible watch --demo --lang pt-BR
python3 -m a2a_crucible watch --journal sender.sqlite --lang pt-BR
```

A verificação ocorre a cada 30 segundos. Envios sem resposta e tarefas pendentes compartilham cinco minutos desde a primeira observação. Outros problemas geram alertas assim que detectados. Saída JSON local. Para HTTPS, salve A2A_ALERT_URL como segredo, teste com `python3 -m a2a_crucible watch --test-webhook --lang pt-BR` e adicione `--webhook` à segunda linha. Não reenvia tarefas, consulta o destinatário nem comprova cobranças. Monitore o processo separadamente. Se parar, não poderá avisar. Preserve o histórico. Antes de alcançar 50 mil linhas ou 8 MiB, abra outro registro para trabalhos independentes. Mantenha as respostas atrasadas no original. Preserve o destino e o estado originais para repetir notificações.

## systemd

Optional example for a system service. Adapt the account, project directory, language and absolute path first. Give that unprivileged sender account access to the private directory. The default uses local logs only. To enable outbound notifications, set an access-restricted EnvironmentFile and append --webhook. Test with the same account before enabling.

```ini
[Unit]
Description=A2A receipt monitor
After=network.target

[Service]
User=sender
WorkingDirectory=/srv/agent
ExecStart=/usr/bin/python3 -m a2a_crucible watch --journal /srv/agent/sender.sqlite --lang en
Restart=on-failure
RestartSec=20
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
```

## Contract

- Append-only local SQLite, one watcher per journal. The adjacent .watch.db and .watch.lock belong to this journal. Keep the directory private and persistent. Restoring an earlier state can replay notifications. A missing, unreadable, oversized or rewritten journal opens a health alert and preserves previous findings. A corrupted state file or an unwritable directory requires intervention. Monitor exit and stdout independently.
- Use --once for an external scheduler. Exit 0 means a complete check without findings, 1 includes waiting or unresolved findings, 2 indicates setup, input or delivery problems. The default loop continues on transient read and delivery errors. --interval 5–3600 and --grace 0–604800 use seconds. Clock changes can affect timers. Matching uses the same evidence as [reconcile](RECONCILE.md). Only recorded attempts count. No inference about invisible transport retries.
- One JSON status per scan on stdout. days_with_new_sends counts UTC observation days when attempts increased after the initial baseline. Repeated polls and receipt updates do not count. This stays local. A day can include test data or retries and cannot prove real adoption.
- An incident is keyed by reason and first supporting row. Pending and missing share a timer. A persistent split remains one incident even if additional results appear. Inspect the complete current report with `python3 -m a2a_crucible reconcile --journal sender.sqlite`. Event changes are open, cleared, changed (condition ended while other findings remain) or test. Closure refers to the condition only. Reason text describes the original finding. Counts group transitions in a scan, sample_rows contains up to five source row numbers, 0 for monitor health.
- HTTPS accepts any 2xx, no redirects. Also logs delivered events locally. Delivery is ordered, at least once. Deduplicate by event_id (also sent as Idempotency-Key). Failures are retried after 15 seconds, doubling up to 15 minutes on scan boundaries. Pending deliveries require the original URL and --webhook. Drain the queue before changing destinations. Only use a trusted receiver accepting JSON. Event metadata includes a timestamp, reason, count, source positions and localized text. No prompts or business identifiers. Access to the original journal still needs protection.
- No account, telemetry or payment needed. A possible hosted option at USD 9 per month for three workflows would add external heartbeat alerts and 30 days of incident history. It is a research question only. Feedback is optional and public. Never post logs, secrets, screenshots or identities.
