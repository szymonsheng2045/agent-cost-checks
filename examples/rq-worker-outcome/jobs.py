"""Two deliberately isolated crash points. Never use with a real queue."""
import os
from pathlib import Path
from rq import Worker

class DieAfterDequeue(Worker):
    def execute_job(self, job, queue):
        # RQ has already dequeued the real job, but no workhorse has started.
        os.kill(os.getpid(), 9)

def export_csv(path, crash=False):
    # This is the actual durable business artifact for one physical attempt.
    with Path(path).open('xb') as stream:
        stream.write(b'id,total\n1,42\n')
        stream.flush()
        os.fsync(stream.fileno())
    if crash:
        os._exit(47)
    return 'complete'
