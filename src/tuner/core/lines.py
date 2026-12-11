def complete(chunk: bytes) -> bytes:
    return chunk[: chunk.rfind(b"\n") + 1]
