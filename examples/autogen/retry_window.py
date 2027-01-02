"""AutoGen replayed tool calls; real SQLite commits, controlled provider clock."""
import asyncio
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from autogen_agentchat.agents import AssistantAgent
from autogen_core import FunctionCall
from autogen_core.models import CreateResult, RequestUsage
from autogen_ext.models.replay import ReplayChatCompletionClient

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import journal
from retry_decisions import assess, claim, request_binding

PAYLOAD=b'{"amount":7}'
START=1000
RETENTION=60


def completion(n):
    return CreateResult(finish_reason='function_calls',content=[FunctionCall(
        id=f'physical-{n}',name='reserve',arguments='{"amount":7}')],
        usage=RequestUsage(prompt_tokens=0,completion_tokens=0),cached=False)


async def run_case(mode, root):
    peer=root/'provider.sqlite'
    sender=root/'sender.sqlite'
    with sqlite3.connect(peer) as db:
        db.executescript('CREATE TABLE effects(id INTEGER PRIMARY KEY,amount INTEGER);'
                         'CREATE TABLE dedupe(key TEXT PRIMARY KEY,payload BLOB,expires INTEGER,effect INTEGER);')
    refs=[]
    clock=START
    request=request_binding('local-reservations',PAYLOAD,'reservation-7')
    observed_attempts=[]
    async def reserve(amount: int) -> str:
        """Reserve a synthetic item for a fixed amount."""
        nonlocal clock
        no=len(refs)+1
        key='reservation-7' if mode!='naive' else 'physical-'+str(no)
        exact=request_binding('local-reservations',PAYLOAD,key)
        try:
            ref=journal.begin(sender,'demo','message-'+str(no),
                operation_id='reservation-7',retry_binding=exact,
                hold_retries=mode=='guarded')
        except journal.RetryHeld:
            return 'HOLD: check original receiver record'
        refs.append(ref)
        clock=START+((RETENTION+1 if mode=='expired' else 1) if no>1 else 0)
        with sqlite3.connect(peer) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM dedupe WHERE expires<=?',(clock,))
            existing=db.execute('SELECT payload,effect FROM dedupe WHERE key=?',(key,)).fetchone()
            if existing:
                if existing[0]!=PAYLOAD:raise ValueError('payload conflict')
                effect=existing[1]
            else:
                effect=db.execute('INSERT INTO effects(amount) VALUES(?)',(amount,)).lastrowid
                db.execute('INSERT INTO dedupe VALUES(?,?,?,?)',(key,PAYLOAD,clock+RETENTION,effect))
        observed_attempts.append(dict(attempt=no,effect=effect,provider_clock=clock))
        if no==1:
            # Independent durable provider commit preceded a lost tool response.
            raise TimeoutError('synthetic acknowledgement loss after commit')
        journal.observe(sender,ref,{'task':{'id':'receipt-'+str(effect),'status':{'state':'COMPLETED'}}},effect_id='effect-'+str(effect))
        return 'confirmed'
    model=ReplayChatCompletionClient([completion(1),completion(2),'Done.'],
         model_info=dict(vision=False,function_calling=True,json_output=False,family='unknown',structured_output=False))
    agent=AssistantAgent('writer',model_client=model,tools=[reserve],max_tool_iterations=2,reflect_on_tool_use=True)
    result=await agent.run(task='Reserve the synthetic item. Retry once if the response is lost.')
    await model.close()
    tool_requests=sum(len(message.content) for message in result.messages if type(message).__name__=='ToolCallRequestEvent')
    assert tool_requests==2
    with sqlite3.connect(peer) as db:
        effects=db.execute('SELECT count(*) FROM effects').fetchone()[0]
    # The provider contract is scoped to the exact stable request, and its
    # lease must still be enforced by the receiver. A historical effect
    # observation is a reason to suppress, not to ask for another write.
    proof=None if mode=='naive' else claim(refs[0],'reservation-7',request,'same_key_dedupe','synthetic-window',START,START+RETENTION)
    unknown=dict(request=request,current='unknown',proof=proof)
    safe_before=assess([unknown],0,START+1)
    safe_after=assess([unknown],0,START+RETENTION+1)
    confirmed=assess([dict(unknown,current='confirmed')],1,START+1)
    assert safe_before['decision']==('hold' if mode=='naive' else 'candidate') and safe_after['decision']=='hold'
    assert confirmed['decision']=='suppress' and not safe_before['retry_authorized']
    actual=[dict(request=request_binding('local-reservations',PAYLOAD,'physical-'+str(i+1) if mode=='naive' else 'reservation-7'),current='confirmed') for i in range(len(refs))]
    return dict(mode=mode,tool_requests=tool_requests,physical_attempts=len(refs),durable_effects=effects,
                attempts=observed_attempts,guarded=mode=='guarded',
                current_business_decision=assess(actual,effects,clock)['decision'],
                within_window=safe_before['decision'],
                after_window=safe_after['decision'],automatic_retry_authorized=False,
                message_types=[type(message).__name__ for message in result.messages])


async def main():
    rows=[]
    with tempfile.TemporaryDirectory() as folder:
        for mode,expected in [('naive',2),('dedupe',1),('expired',2),('guarded',1)]:
            root=Path(folder)/mode;root.mkdir()
            row=await run_case(mode,root)
            assert row['durable_effects']==expected,row
            assert row['physical_attempts']==(1 if mode=='guarded' else 2),row
            rows.append(row)
    print(json.dumps(dict(framework='autogen-agentchat 0.7.5',clock='controlled synthetic TTL',model='ReplayChatCompletionClient (no paid calls)',cases=rows),indent=2))


if __name__=='__main__':
    asyncio.run(main())
