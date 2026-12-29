"""Experimental local transformer architecture owned by uppercase MOCHI."""
from __future__ import annotations
import warnings

BLOCK_SIZE = 128
EMBED_DIM = 128
HEADS = 4
LAYERS = 4

def require_torch():
    # MOCHI doesn't use NumPy, so PyTorch's notice that it is missing only worries people
    warnings.filterwarnings("ignore", message="Failed to initialize NumPy")
    try:
        import torch
        import torch.nn as nn
        import torch.nn.functional as F
    except ImportError as exc:
        raise RuntimeError(
            "MOCHI's local model requires PyTorch. Install a build matching "
            "your hardware from https://pytorch.org/get-started/locally/."
        ) from exc
    return torch, nn, F

LEGACY_ARCHITECTURE = {"block_size": BLOCK_SIZE, "embed_dim": EMBED_DIM, "heads": HEADS, "layers": LAYERS}


def validate_architecture(architecture):
    """Bound allocations before constructing a model from metadata."""
    if not isinstance(architecture, dict) or set(architecture) != set(LEGACY_ARCHITECTURE):
        raise ValueError("Invalid MOCHI architecture fields.")
    if any(type(value) is not int for value in architecture.values()):
        raise ValueError("Architecture values must be integers.")
    block, embed, heads, layers = (architecture[key] for key in ("block_size", "embed_dim", "heads", "layers"))
    if not (16 <= block <= 512 and 16 <= embed <= 256 and 1 <= heads <= 8
            and embed % heads == 0 and 1 <= layers <= 8):
        raise ValueError("Architecture exceeds MOCHI's supported bounds.")
    return dict(architecture)


def build_model(vocab_size: int, architecture=None):
    architecture = validate_architecture(LEGACY_ARCHITECTURE if architecture is None else architecture)
    if type(vocab_size) is not int or not 1 <= vocab_size <= 4096:
        raise ValueError("Vocabulary size is outside supported bounds.")
    block_size, embed_dim, heads, layers = (architecture[k] for k in ("block_size", "embed_dim", "heads", "layers"))
    torch, nn, _ = require_torch()
    class TransformerBlock(nn.Module):
        def __init__(self):
            super().__init__()
            self.norm1 = nn.LayerNorm(embed_dim)
            self.attention = nn.MultiheadAttention(embed_dim, heads, batch_first=True)
            self.norm2 = nn.LayerNorm(embed_dim)
            self.mlp = nn.Sequential(
                nn.Linear(embed_dim, 4 * embed_dim), nn.GELU(),
                nn.Linear(4 * embed_dim, embed_dim),
            )
        def forward(self, value):
            length = value.size(1)
            mask = torch.triu(torch.ones(length, length, dtype=torch.bool, device=value.device), diagonal=1)
            normalized = self.norm1(value)
            value = value + self.attention(normalized, normalized, normalized, attn_mask=mask, need_weights=False)[0]
            return value + self.mlp(self.norm2(value))
    class TinyGPT(nn.Module):
        def __init__(self):
            super().__init__()
            self.token = nn.Embedding(vocab_size, embed_dim)
            self.position = nn.Embedding(block_size, embed_dim)
            self.blocks = nn.Sequential(*[TransformerBlock() for _ in range(layers)])
            self.norm = nn.LayerNorm(embed_dim)
            self.head = nn.Linear(embed_dim, vocab_size)
        def forward(self, token_ids):
            positions = torch.arange(token_ids.size(1), device=token_ids.device)
            hidden = self.token(token_ids) + self.position(positions)
            return self.head(self.norm(self.blocks(hidden)))
    return TinyGPT()
