"""Opt-in hooks for a dedicated HTTPX AsyncClient using A2A 1.0 JSON-RPC."""
import asyncio
import json
import logging
import sqlite3
import weakref
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

import httpx

import journal
from recovery import HEADER, encode_reference
from reconcile import identifier, reconcile, require, unique


def _object(data):
    obj = json.loads(data, object_pairs_hook=unique)
    require(isinstance(obj, dict) and obj.get("jsonrpc") == "2.0", "Expected JSON-RPC 2.0")
    return obj


def _poll(path, scope, task):
    """Only follow an observed task with an unambiguous scoped attempt."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        links = db.execute("""
            SELECT DISTINCT json_extract(data,'$.messageId'), json_extract(data,'$.attemptId')
            FROM a2a_events
            WHERE json_extract(data,'$.kind')='receipt' AND json_extract(data,'$.scope')=?
              AND json_extract(data,'$.taskId')=? LIMIT 2
        """, (scope, task["id"])).fetchall()
    if len(links) == 1:
        msg, attempt = links[0]
        journal.observe(path, dict(scope=scope, messageId=msg, attemptId=attempt), {"task": task})


def _warn():
    # A logging handler failure must not change a successful provider response.
    try:
        logging.getLogger(__name__).warning(
            "A2A observation unavailable. Check the destination before any retry.")
    except Exception:
        pass


class SenderAudit:
    """One trusted destination and sender scope per dedicated client."""

    def __init__(self, path, *, scope, endpoint, tenant="", require_operations=False, hold_retries=False, bind_attempt=False):
        require(identifier(scope) and (tenant == "" or identifier(tenant)), "Invalid sender scope or tenant")
        self.path = Path(path).resolve()
        self.scope, self.tenant = scope, tenant
        self.endpoint = httpx.URL(endpoint)
        require(self.endpoint.is_absolute_url and self.endpoint.scheme in ("http", "https")
                and not self.endpoint.userinfo and not self.endpoint.fragment, "Invalid RPC URL")
        self.require_operations = require_operations or hold_retries or bind_attempt
        self.hold_retries = hold_retries
        self.bind_attempt = bind_attempt
        self._operation = ContextVar("a2a_operation", default=None)
        self._pending = weakref.WeakKeyDictionary()

    @property
    def hooks(self):
        return {"request": [self._before], "response": [self._after]}

    @contextmanager
    def operation(self, key):
        """Provide an existing trusted idempotency key for just one logical action."""
        require(identifier(key), "Invalid operation ID")
        binding = [key]
        token = self._operation.set(binding)
        try:
            yield
        finally:
            binding.clear()  # detached tasks must not inherit a stale action
            self._operation.reset(token)

    async def report(self):
        return await asyncio.to_thread(self._snapshot)

    def _snapshot(self):
        return reconcile([journal.export(self.path, scope=self.scope)], require_operations=self.require_operations)

    async def _before(self, request):
        if request.method in ("GET", "HEAD"):
            return  # discovery, never a send
        require(request.method == "POST" and request.url == self.endpoint,
                "Use a dedicated client for the configured A2A JSON-RPC endpoint")
        try:
            rpc = _object(request.content)
            method, rid, params = rpc["method"], rpc["id"], rpc["params"]
            require(method in ("SendMessage", "GetTask"), "Unsupported A2A method")
            require(type(rid) is int or identifier(rid), "Invalid RPC ID")
            require(params.get("tenant", "") == self.tenant, "Unexpected tenant")
            if method == "GetTask":
                task_id = params["id"]
                require(identifier(task_id), "Invalid task ID")
            else:
                msg = params["message"]["messageId"]
                require(identifier(msg), "Missing outbound message ID")
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError, httpx.RequestNotRead):
            raise ValueError("Expected a buffered A2A 1.0 SendMessage or GetTask for the configured tenant") from None
        require(request not in self._pending, "Use a fresh HTTPX request for every attempt")
        self._pending[request] = None
        if method == "GetTask":
            self._pending[request] = (rid, None, task_id)
            return
        binding = self._operation.get()
        require(binding != [], "Operation context has ended")
        require(binding or not self.require_operations, "A caller operation ID is required before sending")
        if self.bind_attempt:
            require(HEADER not in request.headers, "Reserved receipt binding header")
        ref = await asyncio.to_thread(journal.begin, self.path, self.scope, msg,
                                      operation_id=binding[0] if binding else None,
                                      hold_retries=self.hold_retries)
        if self.bind_attempt:
            request.headers[HEADER] = encode_reference(ref,binding[0])
        self._pending[request] = (rid, ref, None)

    async def _after(self, response):
        entry = self._pending.pop(response.request, None)
        if not entry or not response.is_success:
            return
        rid, ref, task_id = entry
        # This is a buffered client. Leave transport read failures visible to HTTPX.
        if response.headers.get("content-type", "").split(";")[0].strip().lower() == "text/event-stream":
            _warn()
            return
        payload = await response.aread()
        try:
            rpc = _object(payload)
            require(type(rpc.get("id")) is type(rid) and rpc["id"] == rid and "error" not in rpc,
                    "Invalid RPC response")
            result = rpc["result"]
            if ref is not None:
                require(isinstance(result, dict) and set(result) in ({"task"}, {"message"}),
                        "Expected one A2A result")
                await asyncio.to_thread(journal.observe, self.path, ref, result)
            else:
                require(result["id"] == task_id, "GetTask response ID mismatch")
                await asyncio.to_thread(_poll, self.path, self.scope, result)
        except Exception:
            _warn()
