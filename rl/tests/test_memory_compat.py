import pytest
torch=pytest.importorskip('torch')
from trl.trainer.utils import entropy_from_logits
from rl.memory_compat import token_chunked_entropy

@pytest.mark.parametrize('shape',[(1,65,101),(3,15,101),(11,101)])
def test_entropy_chunking_same_values(shape):
    torch.manual_seed(7)
    logits=torch.randn(shape)
    assert torch.equal(entropy_from_logits(logits),token_chunked_entropy(logits))

def test_reentrant_checkpoint_with_frozen_embeddings_keeps_lora_gradients():
    from transformers import Qwen3Config,Qwen3ForCausalLM
    from peft import LoraConfig,get_peft_model
    config=Qwen3Config(vocab_size=128,hidden_size=32,intermediate_size=64,num_hidden_layers=2,
                       num_attention_heads=4,num_key_value_heads=2,head_dim=8)
    model=get_peft_model(Qwen3ForCausalLM(config),LoraConfig(r=2,lora_alpha=4,target_modules=['q_proj','v_proj'],task_type='CAUSAL_LM'))
    model.enable_input_require_grads();model.gradient_checkpointing_enable();model.train()
    ids=torch.randint(0,128,(1,12));loss=model(input_ids=ids,labels=ids,use_cache=False).loss
    assert loss.requires_grad
    loss.backward()
    assert any(p.grad is not None and p.grad.abs().sum()>0 for n,p in model.named_parameters() if 'lora_B' in n)
    assert not model.get_input_embeddings().weight.requires_grad
