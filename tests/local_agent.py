"""Exercise real A2A SDK handlers in memory. No server, API key or model needed."""
import asyncio
import json
from google.protobuf.json_format import MessageToDict
from a2a.server.agent_execution import AgentExecutor
from a2a.server.context import ServerCallContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (AgentCapabilities, AgentInterface, AgentSkill, AgentCard, Message, Part, Role, SendMessageRequest,
                       StreamResponse, Task, TaskState, TaskStatus)
from sdk_replay import run


class Counter(AgentExecutor):
    def __init__(self):
        self.calls = 0

    async def execute(self, context, event_queue):
        self.calls += 1
        await event_queue.enqueue_event(Task(
            id=context.task_id, context_id=context.context_id,
            status=TaskStatus(state=TaskState.TASK_STATE_COMPLETED)))

    async def cancel(self, context, event_queue):
        raise NotImplementedError


async def main():
    agent = Counter()
    card = AgentCard(
        name="Counter", version="1.0", description="Local counter for testing.",
        default_input_modes=["text/plain"], default_output_modes=["text/plain"],
        capabilities=AgentCapabilities(streaming=False),
        skills=[AgentSkill(id="count", name="Count", description="Count runs.", tags=["demo"])],
        supported_interfaces=[AgentInterface(url="https://example.invalid/a2a",
                                              protocol_binding="JSONRPC", protocol_version="1.0")])
    handler = DefaultRequestHandler(agent_executor=agent, task_store=InMemoryTaskStore(),
                                    agent_card=card)
    async def send():
        request = SendMessageRequest(message=Message(
            message_id="one", role=Role.ROLE_USER, parts=[Part(text="count")]))
        result = await handler.on_message_send(request, ServerCallContext())
        return dict(scope="local", messageId="one", event=MessageToDict(StreamResponse(task=result)))

    first = await send()
    second = await send()
    payload = b"".join((json.dumps(row) + "\n").encode() for row in (first, first, second))
    report = run("a2a", payload)
    assert agent.calls == 2 and report["distinct_completed_tasks"] == 2
    assert report["repeated_terminal_observations"] == 1
    assert report["task_first_lines"] == [[1, 3]]
    print("In-memory agent: 2 sends + 1 replayed observation ->", agent.calls,
          "executor calls,", report["distinct_completed_tasks"], "completed task IDs")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), 10))
