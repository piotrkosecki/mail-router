import pytest
from pydantic import ValidationError

from mail_router.config import Settings


@pytest.mark.parametrize("key", [None, "", " ", "two words", "a\nb"])
def test_required_key_fails_closed(key):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, api_key=key, require_api_key=True)


def test_loads_dotenv_file_and_redacts_secrets(tmp_path):
    env_file = tmp_path / "test.env"
    env_file.write_text("RATE_PER_MINUTE=22\nAPI_KEY=local-test-key\nAPP_IMAGE=test\n")
    settings = Settings(_env_file=env_file)
    assert settings.rate_per_minute == 22
    assert settings.api_key.get_secret_value() == "local-test-key"
    assert "local-test-key" not in repr(settings)
