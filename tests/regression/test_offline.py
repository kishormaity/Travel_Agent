from unittest.mock import Mock

import httpx
import pytest


def test_unexpected_transport_blocked(monkeypatch, request):
    # Even a broken guard can only reach an in-memory sentinel.
    with httpx.HTTPTransport() as transport:
        sentinel = Mock()
        monkeypatch.setattr(transport._pool, "handle_request", sentinel)
        with pytest.raises(RuntimeError, match="blocked"):
            transport.handle_request(httpx.Request("PUT", "https://example.invalid"))
        sentinel.assert_not_called()
        attempts = request.getfixturevalue("offline_attempts")
        assert attempts == ["HTTPTransport.handle_request"]
        attempts.clear()
