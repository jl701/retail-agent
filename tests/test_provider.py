import io
import json
import pytest
from retail_agent.provider import DeepSeek,Ledger,BudgetExceeded,ProviderError

def test_usage_ledger_counts_cached_tokens_without_secrets(tmp_path,monkeypatch):
    secret='test-placeholder-not-a-real-key';monkeypatch.setenv('INTERVIEW_API_KEY',secret)
    monkeypatch.delenv('DEEPSEEK_API_KEY',raising=False)
    response={'model':'test-returned-service-version','choices':[{'message':{'content':'READY'}}],
              'usage':{'prompt_tokens':1000,'prompt_cache_hit_tokens':800,'prompt_cache_miss_tokens':200,'completion_tokens':10}}
    monkeypatch.setattr('retail_agent.provider.urlopen',lambda *a,**k:io.BytesIO(json.dumps(response).encode()))
    ledger=Ledger(tmp_path/'usage.db');result,meta=DeepSeek(ledger).complete([{'role':'user','content':'Synthetic data'}],max_tokens=16)
    assert meta['cost_upper_cny']==pytest.approx((800*.04+200*2+10*8)/1e6)
    assert secret not in json.dumps(ledger.summary())
    assert ledger.summary()['rows'][0]['model']=='test-returned-service-version'

def test_unknown_result_reservation_is_not_refunded(tmp_path,monkeypatch):
    monkeypatch.setenv('INTERVIEW_API_KEY','test-placeholder')
    def timeout(*a,**k): raise TimeoutError()
    monkeypatch.setattr('retail_agent.provider.urlopen',timeout)
    ledger=Ledger(tmp_path/'usage.db')
    with pytest.raises(ProviderError): DeepSeek(ledger).complete([{'role':'user','content':'test'}])
    assert ledger.summary()['unsettled']==1 and ledger.summary()['conservative_spend_cny']>0

def test_oversize_input_blocked_before_request(tmp_path,monkeypatch):
    monkeypatch.setenv('INTERVIEW_API_KEY','test-placeholder');ledger=Ledger(tmp_path/'usage.db')
    with pytest.raises(BudgetExceeded): DeepSeek(ledger).complete([{'role':'user','content':'x'*24000}])
    assert ledger.summary()['requests']==0
