import pytest
import json
from fastapi import HTTPException
from retail_agent.api import create_app,Create,Turn

def test_endpoint_logic_without_http(tmp_path):
    app=create_app(tmp_path)
    routes={r.name:r.endpoint for r in app.routes if hasattr(r,'endpoint')}
    a=routes['create'](Create(backend='offline_workflow'))
    b=routes['create'](Create(backend='offline_workflow'))
    sid=a['session_id'];auth='Bearer '+a['session_token']
    with pytest.raises(HTTPException): routes['state'](sid,'Bearer '+b['session_token'])
    result=routes['turn'](sid,Turn(message='改地址',intent={'email':'lin@example.test','order_id':'O100','address':'上海市模拟路88号'}),auth)
    proposal=result['state']['execution_state']['proposal']
    assert proposal
    result=routes['turn'](sid,Turn(message='确认',confirm_proposal_id=proposal['proposal_id']),auth)
    assert result['state']['task_state']['phase']=='completed'
    trace=routes['trace'](sid,auth)
    assert sum(r['kind']=='business_commit' for r in trace)==1
    assert a['session_token'] not in str(trace)
    reopened=create_app(tmp_path)
    get_state=next(r.endpoint for r in reopened.routes if r.name=='state')
    assert get_state(sid,auth)['state']['task_state']['phase']=='completed'

def test_schema_and_missing_information(tmp_path):
    app=create_app(tmp_path);routes={r.name:r.endpoint for r in app.routes if hasattr(r,'endpoint')}
    s=routes['create'](Create(backend='offline_workflow'))
    r=routes['turn'](s['session_id'],Turn(message='地址错了'), 'Bearer '+s['session_token'])
    assert json.loads(r['answer'])['missing_fields']==['email']
    assert r['state']['execution_state']['checkpoint'] is None
