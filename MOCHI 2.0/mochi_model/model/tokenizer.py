"""Native, versioned tokenizers for MOCHI's own transformer.

The legacy character vocabulary remains readable. UTF-8 byte tokens have a
fixed 256-symbol vocabulary and losslessly encode arbitrary Unicode without an
external tokenizer library or a learned vocabulary file.
"""
from __future__ import annotations


class CharacterTokenizer:
    kind = "character-v1"

    def __init__(self, vocabulary):
        if (not isinstance(vocabulary, list) or not vocabulary or len(vocabulary) > 4096
                or not all(isinstance(c, str) and len(c) == 1 for c in vocabulary)
                or len(set(vocabulary)) != len(vocabulary)):
            raise ValueError("Invalid character vocabulary.")
        self.vocabulary = vocabulary[:]
        self.ids = {char: i for i, char in enumerate(vocabulary)}
        self.vocab_size = len(vocabulary)

    def encode(self, text):
        # Never silently remove characters from a prompt; return a contextual
        # fallback answer instead if the legacy vocabulary cannot represent it.
        return [self.ids[c] for c in text]

    def decode(self, ids):
        return "".join(self.vocabulary[i] for i in ids)


class ByteTokenizer:
    kind = "utf8-byte-v1"
    vocab_size = 256

    def encode(self, text):
        return list(text.encode("utf-8"))

    def decode(self, ids, *, errors="strict"):
        return bytes(ids).decode("utf-8", errors=errors)


def from_checkpoint(checkpoint):
    fmt = checkpoint.get("format")
    version = checkpoint.get("format_version")
    if fmt == "mochi-tiny-character-gpt" and version == 1:
        return CharacterTokenizer(checkpoint.get("vocabulary"))
    if fmt == "mochi-local-byte-gpt" and version == 2:
        if checkpoint.get("tokenizer") != {"kind": "utf8-byte-v1", "vocab_size": 256}:
            raise ValueError("Unsupported byte tokenizer metadata.")
        return ByteTokenizer()
    raise ValueError("Unsupported checkpoint format.")
