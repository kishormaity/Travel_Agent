# A07 — Offline Test Safety Verification

- `tests/regression/conftest.py` installs an `autouse=True` `block_external_network` fixture monkeypatching `httpx.Client.get/post`, `httpx.AsyncClient.get/post`, and `requests.get/post` to raise `RuntimeError`.
- Verified in runtime: `test_same_currency_conversion_short_circuits` hit `client.get(...)` and was immediately blocked by `block_external_network`.
