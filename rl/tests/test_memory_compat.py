import pytest
torch=pytest.importorskip('torch')
from trl.trainer.utils import entropy_from_logits
from rl.memory_compat import token_chunked_entropy

@pytest.mark.parametrize('shape',[(1,65,101),(3,15,101),(11,101)])
def test_entropy_chunking_same_values(shape):
    torch.manual_seed(7)
    logits=torch.randn(shape)
    assert torch.equal(entropy_from_logits(logits),token_chunked_entropy(logits))
