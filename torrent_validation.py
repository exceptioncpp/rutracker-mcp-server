"""Bounded structural validation of BitTorrent metainfo (BEP 3 and 52).

Keep the original bytes. No re-encoding, piece verification or file access.
"""

import re

MAX_RESPONSE_BYTES = 10 * 1024 * 1024


def _require(condition) -> None:
    if not condition:
        raise ValueError("Invalid .torrent metainfo.")


def _decode(data: bytes):
    """Read one bencoded value with bounded recursion and allocation."""
    pos = 0
    count = 0

    def read(depth):
        nonlocal pos, count
        count += 1
        _require(depth <= 64 and count <= 300_000 and pos < len(data))
        tag = data[pos:pos + 1]
        pos += 1
        if tag == b"i":
            end = data.find(b"e", pos, pos + 22)
            _require(end > pos and re.fullmatch(rb"0|-?[1-9][0-9]*", data[pos:end]))
            value = int(data[pos:end])
            pos = end + 1
            return value
        if tag in (b"d", b"l"):
            result = {} if tag == b"d" else []
            while data[pos:pos + 1] != b"e":
                if tag == b"d":
                    _require(data[pos:pos + 1].isdigit())
                    key = read(depth + 1)
                    _require(key not in result)
                    result[key] = read(depth + 1)
                else:
                    result.append(read(depth + 1))
            pos += 1
            return result
        start = pos - 1
        end = data.find(b":", pos, pos + 9)
        _require(end >= pos and re.fullmatch(rb"0|[1-9][0-9]*", data[start:end]))
        pos = end + 1 + int(data[start:end])
        _require(pos <= len(data))
        return data[end + 1:pos]

    value = read(0)
    _require(pos == len(data))
    return value


def _length(entry) -> int:
    _require(isinstance(entry, dict))
    size = entry.get(b"length")
    _require(isinstance(size, int) and size >= 0)
    return size


def _check_v1(info, piece_size):
    _require((b"length" in info) != (b"files" in info))
    if b"files" in info:
        files = info[b"files"]
        _require(isinstance(files, list) and files)
        total = 0
        for entry in files:
            total += _length(entry)
            path = entry.get(b"path")
            _require(isinstance(path, list) and path and all(isinstance(p, bytes) and p for p in path))
    else:
        total = _length(info)
    pieces = info.get(b"pieces")
    expected = (total + piece_size - 1) // piece_size
    _require(total > 0 and isinstance(pieces, bytes) and len(pieces) == 20 * expected)


def _check_v2(node, piece_size, layers):
    _require(isinstance(node, dict) and node)
    for name, child in node.items():
        _require(name and isinstance(child, dict))
        if b"" not in child:
            _check_v2(child, piece_size, layers)
            continue
        _require(len(child) == 1)
        entry = child[b""]
        size = _length(entry)
        if size:
            root = entry.get(b"pieces root")
            _require(isinstance(root, bytes) and len(root) == 32)
            if size > piece_size:
                layer = layers.get(root)
                pieces = (size + piece_size - 1) // piece_size
                _require(isinstance(layer, bytes) and len(layer) == 32 * pieces)


def validate_torrent(data: bytes) -> bytes:
    _require(isinstance(data, bytes) and len(data) <= MAX_RESPONSE_BYTES and data.startswith(b"d"))
    meta = _decode(data)
    info = meta.get(b"info")
    _require(isinstance(info, dict))
    name = info.get(b"name")
    _require(isinstance(name, bytes) and name)
    piece_size = info.get(b"piece length")
    _require(isinstance(piece_size, int) and piece_size > 0)
    if b"meta version" in info:
        _require(info[b"meta version"] == 2)
        _require(piece_size >= 16384 and piece_size & (piece_size - 1) == 0)
        layers = meta.get(b"piece layers")
        _require(isinstance(layers, dict))
        _check_v2(info.get(b"file tree"), piece_size, layers)
        if not any(key in info for key in (b"pieces", b"files", b"length")):
            return data
    _check_v1(info, piece_size)
    return data
