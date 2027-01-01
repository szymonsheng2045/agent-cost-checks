"""A real 202, a child-process exit and a separate observer. No remote services."""
import json
from multiprocessing import get_context
import os
from pathlib import Path
import socket
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import time

from fastapi import BackgroundTasks, FastAPI
import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import journal
import watch


def serve(root, boundary, control):
    app = FastAPI()

    def exit_after_ack():
        if control.poll(10) and control.recv() == "exit":
            os._exit(41)  # Only in this fixture's disposable server child.
        os._exit(42)

    def dispatch():
        if boundary == "before-send":
            control.send("not-started")
            exit_after_ack()
        attempt = journal.begin(root / "sender.sqlite", "demo", "m1", operation_id="op1")
        # The fixture's downstream service commits before the sender can persist a receipt.
        reply = {"message": {"messageId": "downstream-confirmation"}}
        with sqlite3.connect(root / "receiver.sqlite") as db:
            db.execute("CREATE TABLE receipt(attempt TEXT PRIMARY KEY, reply TEXT)")
            db.execute("INSERT INTO receipt VALUES (?,?)", (json.dumps(attempt), json.dumps(reply)))
        if boundary == "after-receipt":
            journal.observe(root / "sender.sqlite", attempt, reply)
        control.send("committed")
        exit_after_ack()

    @app.post("/submit", status_code=202)
    async def submit(tasks: BackgroundTasks):
        tasks.add_task(dispatch)
        return {"queued": True}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False,
                                              loop="asyncio", http="h11", ws="none", env_file=None))

        sock.listen(1)
        control.send(sock.getsockname()[1])
        server.run(sockets=[sock])


def exercise(root, boundary):
    ctx = get_context("spawn")
    pipe, child = ctx.Pipe()
    process = ctx.Process(target=serve, args=(root, boundary, child))
    process.start()
    child.close()
    try:
        if not pipe.poll(20):
            raise TimeoutError("Server startup")
        port = pipe.recv()
        with httpx.Client(trust_env=False, timeout=5) as client:
            response = client.post(f"http://127.0.0.1:{port}/submit")
        assert response.status_code == 202 and response.json() == {"queued": True}
        expected = "not-started" if boundary == "before-send" else "committed"
        if not pipe.poll(10) or pipe.recv() != expected:
            raise RuntimeError("unexpected child state")
        pipe.send("exit")
        process.join(timeout=10)
        assert process.exitcode == 41
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        pipe.close()

    path = root / "sender.sqlite"
    if boundary == "before-send":
        assert not path.exists() and not (root / "receiver.sqlite").exists()
        print(json.dumps(dict(exit_at=boundary, http=202, receiver_rows=0, sender_rows=0,
                              first="no attempt to reconcile")))
        return
    notices = []
    now = int(time())
    with watch.state(path) as db:
        observer = watch.Monitor(path, db, grace=0, output=notices.append)
        _, first = observer.tick(now)
    # Reopen state, as on monitor restart. An existing incident must not page again.
    with watch.state(path) as db:
        observer = watch.Monitor(path, db, grace=0, output=notices.append)
        observer.tick(now + 30)
        with sqlite3.connect(root / "receiver.sqlite") as peer:
            rows = peer.execute("SELECT attempt,reply FROM receipt").fetchall()
        assert len(rows) == 1
        if boundary == "before-receipt":
            assert [n["reason"] for n in notices] == ["missing_receipt"]
            attempt, reply = map(json.loads, rows[0])
            assert json.loads(journal.export(path))["attemptId"] == attempt["attemptId"]
            journal.observe(path, attempt, reply)
        _, final = observer.tick(now + 60)
    changes = [n["change"] for n in notices]
    assert changes == (["open", "cleared"] if boundary == "before-receipt" else [])
    assert first["attempts"] == final["attempts"] == 1 and final["status"] == "ok"
    print(json.dumps(dict(exit_at=boundary, http=response.status_code, receiver_rows=len(rows),
                          first=first["status"], notifications=changes, final=final["status"])))


if __name__ == "__main__":
    for case in ("before-send", "before-receipt", "after-receipt"):
        with TemporaryDirectory() as tmp:
            exercise(Path(tmp), case)
