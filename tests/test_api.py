from fastapi.testclient import TestClient
from retail_agent.api import create_app
import os
import pytest

# This environment denies even asyncio's local socket pair. Enable only with network permission.
pytestmark=pytest.mark.skipif(os.getenv('RETAIL_NETWORK_TESTS')!='1',reason='HTTP/ASGI integration requires permitted local sockets')

def test_full_offline_api_and_isolation(tmp_path):
    app=create_app(tmp_path);client=TestClient(app)
    first=client.post('/sessions',json={'backend':'offline_workflow'}).json()
    second=client.post('/sessions',json={'backend':'offline_workflow'}).json()
    path='/sessions/'+first['session_id'];headers={'Authorization':'Bearer '+first['session_token']}
    assert client.get(path).status_code==404
    assert client.get(path,headers={'Authorization':'Bearer '+second['session_token']}).status_code==404
    response=client.post(path+'/turn',headers=headers,json={'message':'改地址','intent':{'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'}})
    assert response.status_code==200,response.text
    proposal=response.json()['state']['execution_state']['proposal']
    assert proposal
    response=client.post(path+'/turn',headers=headers,json={'message':'确认','confirm_proposal_id':proposal['proposal_id']})
    assert response.status_code==200,response.text
    assert response.json()['state']['task_state']['phase']=='completed'
    trace=client.get(path+'/trace',headers=headers).json()
    assert sum(e['kind']=='business_commit' for e in trace)==1
    assert first['session_token'] not in str(trace)
    restarted=TestClient(create_app(tmp_path))
    assert restarted.get(path,headers=headers).json()['state']['task_state']['phase']=='completed'
    assert client.get('/').status_code==200

def test_api_strict_and_stale_confirmation(tmp_path):
    client=TestClient(create_app(tmp_path));s=client.post('/sessions',json={'backend':'offline_workflow'}).json()
    h={'Authorization':'Bearer '+s['session_token']};p='/sessions/'+s['session_id']+'/turn'
    assert client.post(p,headers=h,json={'message':'确认','confirm_proposal_id':'made-up'}).status_code==409
    assert client.post('/sessions',json={'backend':'paid-other-provider'}).status_code==422
