"""What the realtime test tells the admin when it fails: the provider's words,
never an exception's text from this server (code scanning #104)."""

from homeframe.api.voice_realtime import _failure
from homeframe.voice.realtime.providers import ProviderError


def test_the_provider_is_quoted_and_nothing_else_is() -> None:
    assert _failure(ProviderError("Invalid  API\nkey")) == "The provider refused: Invalid API key"
    assert _failure(ProviderError("")) == "The provider refused."
    assert _failure(TimeoutError()) == "The provider did not answer in time."
    leak = OSError(2, "No such file", "/srv/secret/path")
    assert _failure(leak) == "Couldn't reach the provider."
    assert "/srv" not in _failure(RuntimeError("/srv/secret/path"))
