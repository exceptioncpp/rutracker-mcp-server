import unittest

from torrent_validation import validate_torrent


def encode(value):
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    if isinstance(value, dict):
        return b"d" + b"".join(encode(k) + encode(value[k]) for k in sorted(value)) + b"e"
    if isinstance(value, list):
        return b"l" + b"".join(map(encode, value)) + b"e"
    return b"i%d" % value + b"e"


class TorrentTests(unittest.TestCase):
    def setUp(self):
        self.info = {b"name": b"test", b"piece length": 16384, b"pieces": b"a" * 20, b"length": 1}

    def test_valid_file_and_original_bytes(self):
        data = encode({b"info": self.info})
        self.assertIs(validate_torrent(data), data)

    def test_multi_file_piece_count(self):
        del self.info[b"length"]
        self.info[b"files"] = [{b"length": 8192, b"path": [b"folder", path]} for path in (b"a", b"b")]
        validate_torrent(encode({b"info": self.info}))
        self.info[b"files"][0][b"length"] += 1
        with self.assertRaises(ValueError):
            validate_torrent(encode({b"info": self.info}))

    def test_bad_metadata(self):
        for changes in ({b"length": -1}, {b"piece length": 0}, {b"files": []},
                        {b"name": b""}, {b"pieces": b"a" * 19}, {b"meta version": 3}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_torrent(encode({b"info": self.info | changes}))

    def test_malformed_bencode(self):
        good = encode({b"info": self.info})
        for payload in (b"dummy", b"de", b"d4:infodee", b"d1:ai03ee", b"d1:ai-0ee",
                        b"d1:ad" * 100, b"d4:infode" + good[1:], good[:-1], good + b"trash",
                        b"d1:x999999999:xe", b"d1:xi" + b"1" * 10000 + b"ee"):
            with self.subTest(prefix=payload[:10]), self.assertRaises(ValueError):
                validate_torrent(payload)

    def test_v2_file_tree_and_layers(self):
        root = b"b" * 32
        info = {b"meta version": 2, b"name": b"test", b"piece length": 16384,
                b"file tree": {b"test": {b"": {b"length": 20000, b"pieces root": root}}}}
        validate_torrent(encode({b"info": info, b"piece layers": {root: b"c" * 64}}))
        with self.assertRaises(ValueError):
            validate_torrent(encode({b"info": info, b"piece layers": {}}))
