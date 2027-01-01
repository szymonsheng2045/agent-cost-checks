"""Fault injection with a2a-sdk 1.4.1, no remote provider or billing."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import journal


async def gateway(path):
    async def dispatch():
        print('send', flush=True)
        return json.loads(sys.stdin.readline())
    await journal.send(path, 'demo', 'm', dispatch)
    print('committed', flush=True)
    sys.stdin.readline()


def inspect(path):
    data = journal.export(path)
    p = subprocess.run([sys.executable, str(ROOT/'check.py'), 'reconcile', '-'],
                       input=data, timeout=10, capture_output=True)
    report = json.loads(p.stdout)
    assert p.returncode == int(report['result'] == 'review')
    return report


async def test():
    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.tasks import InMemoryTaskStore
    from a2a.server.context import ServerCallContext
    from a2a.types import (AgentCard, AgentCapabilities, AgentInterface, AgentSkill,
                           Message, Part, Role, SendMessageRequest, StreamResponse)
    from google.protobuf.json_format import MessageToDict
    from local_agent import Counter

    counter = Counter()
    handler = DefaultRequestHandler(agent_executor=counter, task_store=InMemoryTaskStore(),
        agent_card=AgentCard(name='Test', description='Local only', version='1',
            capabilities=AgentCapabilities(streaming=False),
            default_input_modes=['text/plain'], default_output_modes=['text/plain'],
            skills=[AgentSkill(id='count', name='count', description='local', tags=['local'])],
            supported_interfaces=[AgentInterface(url='https://example.invalid',
                protocol_binding='JSONRPC', protocol_version='1.0')]))

    async def once(path, mode):
        proc = await asyncio.create_subprocess_exec(sys.executable, __file__, 'gateway', str(path),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        try:
            assert await proc.stdout.readline() == b'send\n'
            if mode != 'before':
                req = SendMessageRequest(message=Message(message_id='m', role=Role.ROLE_USER,
                                                         parts=[Part(text='fixture')]))
                task = await handler.on_message_send(req, ServerCallContext())
                if mode == 'saved':
                    event = MessageToDict(StreamResponse(task=task))
                    proc.stdin.write((json.dumps(event) + '\n').encode())
                    await proc.stdin.drain()
                    assert await proc.stdout.readline() == b'committed\n'
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()

    with TemporaryDirectory() as tmp:
        for label, modes, calls, unresolved in [
            ('before dispatch', ['before'], 0, 1),
            ('before receipt', ['lost'], 1, 1),
            ('lost then retry', ['lost', 'saved'], 2, 1),
            ('after commit', ['saved'], 1, 0),
            ('both visible', ['saved', 'saved'], 2, 0),
        ]:
            before = counter.calls
            path = Path(tmp)/(label+'.sqlite')
            for mode in modes:
                await once(path, mode)
            r = inspect(path)
            assert all(inspect(path) == r for _ in range(2))
            assert counter.calls - before == calls and r['attempts'] == len(modes)
            assert r['unresolved'] == unresolved
            assert r['result'] == ('ok' if label == 'after commit' else 'review')
            print(label, 'calls', calls, 'attempts', r['attempts'], 'matched', r['matched'],
                  'unresolved', unresolved, 'result', r['result'])
            if label == 'lost then retry':
                assert r['issues'] == [{'reason':'missing_receipt', 'lines':['1:1']}]
                assert r['distinct_results'] == 1
            if label == 'both visible':
                assert r['issues'][0]['reason'] == 'multiple_results'


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Re-enable assertions')
    if sys.argv[1:2] == ['gateway']:
        asyncio.run(gateway(sys.argv[2]))
    else:
        asyncio.run(asyncio.wait_for(test(), 45))
