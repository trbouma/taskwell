"""Synthetic interoperability vectors from the Acorn codec used by Clear402."""
import base64
import hashlib
import unittest

import cbor2

from taskwell.token_sharing import shared, standard


class Sharing(unittest.TestCase):
    def test_acorn_padding_and_case(self):
        for n, digest in enumerate((
            "27cddf79dd00b889865a950badf1921cb41d049d420e31c3912dc15304eaef6e",
            "303f28e2b63bd9d0a7126ea0ad25f7a187a9b400ad743ba77653f32a06f20637",
            "467ee3d411115af095385394839c99dc1e96506d4cd232975d906f8e29bfc43e",
        )):
            proof = dict(a=1, s="synthetic" + "x" * n, c=bytes([2]) + b"x" * 32)
            body = dict(m="https://example.invalid", u="cmu-008057f10479383f",
                        t=[dict(i=bytes(8), p=[proof])])
            token = "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(body)).decode()
            self.assertEqual(hashlib.sha256(shared(token).encode()).hexdigest(), digest)
            for value in (token, token.rstrip("=")):
                self.assertEqual(standard(shared(value).upper()), value)
                self.assertEqual(standard(shared(value)), value)

    def test_wrapping_does_not_expand_decoded_limit(self):
        token = "cashuB" + base64.urlsafe_b64encode(bytes(6139)).decode().rstrip("=")
        self.assertEqual(len(token), 8192)
        self.assertEqual(standard(shared(token)), token)
        with self.assertRaises(ValueError):
            standard(token + "q")
