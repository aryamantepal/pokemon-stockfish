import json

from arena.accounts import load_accounts


def test_the_python_reader_skips_a_token_hash_that_is_not_64_lowercase_hex(tmp_path):
    """deploy/arena-accounts.js ``parseStore`` drops such a row; the Python reader only checked the length, so it
    stamped results for a name the server did not treat as registered."""
    rows = {name: {"league": "human", "tokenHash": h} for name, h in
            {"good": "0" * 64, "upper": "A" * 64, "nothex": "g" * 64, "short": "0" * 63}.items()}
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({"version": 1, "accounts": rows}))
    assert sorted(load_accounts(path)) == ["good"]
