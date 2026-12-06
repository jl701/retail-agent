"""Bound diagnostic entropy workspace without changing SFT or GRPO losses.

TRL 0.22.2's entropy helper chunks dimension zero. For [B,T,V] and B=1,
that still expands the entire T*V tensor. Flattening leading dimensions lets
the same upstream helper process 32 token rows at a time, then restores shape.
"""
def token_chunked_entropy(logits):
    from trl.trainer.utils import entropy_from_logits
    shape=logits.shape[:-1]
    return entropy_from_logits(logits.reshape(-1,logits.shape[-1]),chunk_size=32).reshape(shape)

def install():
    import trl.trainer.sft_trainer as sft
    import trl.trainer.grpo_trainer as grpo
    sft.entropy_from_logits=token_chunked_entropy
    grpo.entropy_from_logits=token_chunked_entropy
