"""Two local Celery worker processes, two isolated queues, no live agent."""
import asyncio
import json
import multiprocessing as mp
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event

import httpx
from celery import Celery
from celery.contrib.testing.worker import start_worker
from celery.signals import task_postrun

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sender_audit import SenderAudit
import journal
from reconcile import reconcile

URL = "https://peer.invalid/rpc"


def configure(root):
    for key in list(os.environ):
        if key.startswith("CELERY_"):
            del os.environ[key]
    app = Celery("isolated_handoff", broker="filesystem://", set_as_current=False)
    app.conf.update(
        broker_transport_options={"data_folder_in": str(root/"queue"), "data_folder_out": str(root/"queue"),
                                  "control_folder": str(root/"control"), "polling_interval": 0.1},
        task_ignore_result=True, accept_content=["json"], task_serializer="json",
        worker_enable_remote_control=False, task_always_eager=False, task_default_queue="initial",
    )
    if not app.conf.broker_url.startswith("filesystem://") or app.conf.result_backend:
        raise RuntimeError("This fixture needs a private filesystem broker and no result backend")
    return app


async def deliver(root, key, number):
    def peer(req):
        rpc = json.loads(req.content)
        if number == 0:
            raise httpx.ReadTimeout("local reply lost", request=req)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"],
                               "result": {"task": {"id": "held-task", "status": {"state": "TASK_STATE_COMPLETED"}}}})

    audit = SenderAudit(root/"sends.db", scope="store", endpoint=URL, require_operations=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(peer), event_hooks=audit.hooks,
                                 trust_env=False) as client:
        with audit.operation(key):
            await client.post(URL, json={"jsonrpc": "2.0", "id": number, "method": "SendMessage",
                              "params": {"message": {"messageId": f"wire-{number}"}}})


def worker(folder, queue):
    root = Path(folder)
    app = configure(root)
    done = Event()

    @app.task(name="local.send", bind=True, max_retries=1)
    def send(self):
        try:
            asyncio.run(deliver(root, self.request.id, self.request.retries))
        except httpx.ReadTimeout as exc:
            # A deliberate fault control. Do not automatically repeat side effects in production.
            raise self.retry(exc=exc, queue="recovery", countdown=0)

    @task_postrun.connect(weak=False)
    def finished(sender=None, state=None, **kwargs):
        if sender.name == "local.send":
            (root/queue).write_text(json.dumps([state, os.getpid()]))
            done.set()

    with start_worker(app, pool="solo", queues=[queue], perform_ping_check=False, loglevel="ERROR"):
        if not done.wait(15):
            raise TimeoutError("No completed local task")


def run():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        for part in ["queue", "control"]:
            (root/part).mkdir()
        app = configure(root)
        task = app.send_task("local.send", queue="initial")
        workers = []
        for queue in ["initial", "recovery"]:
            p = mp.get_context("spawn").Process(target=worker, args=(folder, queue))
            p.start()
            p.join(25)
            if p.is_alive():
                p.terminate()
                p.join()
                raise TimeoutError("Local worker did not finish")
            if p.exitcode:
                raise RuntimeError("Local worker error")
            workers.append(json.loads((root/queue).read_text()))
        if [row[0] for row in workers] != ["RETRY", "SUCCESS"] or workers[0][1] == workers[1][1]:
            raise RuntimeError("Expected a retry followed by success on another worker")
        snapshot = journal.export(root/"sends.db")
        rows = [json.loads(line) for line in snapshot.splitlines()]
        sends = [row for row in rows if row["kind"] == "send"]
        if (len(sends) != 2 or {row["operationId"] for row in sends} != {task.id}
                or len({row["messageId"] for row in sends}) != 2
                or len({row["attemptId"] for row in sends}) != 2):
            raise RuntimeError("Incorrect send correlation")
        report = reconcile([snapshot], require_operations=True)
        if (report["operations"]["requests"] != 1 or report["matched"] != 1
                or report["unresolved"] != 1 or report["retry_authorized"]
                or report["issues"] != [{"reason": "missing_receipt", "lines": ["1:1"]}]):
            raise RuntimeError("The first missing receipt should still be visible")
        print(json.dumps({"worker_states": [w[0] for w in workers], "distinct_worker_processes": 2,
                          "distinct_wire_ids": 2, "report": report}, indent=2))


if __name__ == "__main__":
    run()
