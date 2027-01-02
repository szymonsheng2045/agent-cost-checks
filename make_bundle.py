"""Create the optional drop-in a2a_crucible directory without installing a package."""
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent
FILES = ("check.py", "journal.py", "recovery.py", "remote_receipts.py", "receipt_endpoint.py", "provider_evidence.py", "provider_reader.py", "business_outcomes.py", "business_tracker.py", "retry_decisions.py", "retry_labels.json", "a2a/BUSINESS.md", "a2a/RETRY.md", "a2a/REMOTE.md", "watch.py", "incremental.py", "heartbeat.py", "watch_labels.json", "a2a/WATCH.md", "sender_audit.py", "operation_audit.py", "reconcile.py",
         "receipt_text.py", "receipt_labels.json", "a2a/operations.csv", "a2a/attempts.jsonl",
         "a2a/demo.jsonl", "portkey/demo.jsonl", "LICENSE", "a2a/HTTPX.md", "a2a/RECOVERY.md")


def build(output):
    # Isolate the standalone scripts' local imports from the host application's modules.
    with zipfile.ZipFile(output, "x") as archive:
        def add(name, data):
            info = zipfile.ZipInfo("a2a_crucible/" + name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)

        add("__init__.py", b'"""A2A Crucible offline checks."""\n')
        for name in FILES:
            body = (ROOT / name).read_bytes()
            if name.endswith(".py"):
                body = re.sub(rb"(?m)^( *)from (reconcile|receipt_text|incremental|heartbeat|watch|operation_audit|recovery|remote_receipts|receipt_endpoint|provider_evidence|provider_reader|business_outcomes|business_tracker|retry_decisions) import ",
                              rb"\1from .\2 import ", body)
                body = re.sub(rb"(?m)^( *)import journal$", rb"\1from . import journal", body)
            add("__main__.py" if name == "check.py" else name, body)


if __name__ == "__main__":
    build(Path("a2a-crucible-sender.zip"))
