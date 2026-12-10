import pytest

from app.config import Settings
from app.main import create_app
from app.security import hash_password


@pytest.fixture
def app_factory(tmp_path):
    def build(**overrides):
        extractor = overrides.pop("extractor", None)
        values = {
            "password_hash": hash_password("correct horse battery staple"),
            "secret_key": "test-secret-key-that-is-at-least-32-bytes",
            "data_dir": tmp_path,
            "bind": "127.0.0.1",
            "session_days": 30,
            "cookie_secure": "auto",
        }
        values.update(overrides)
        return create_app(Settings(**values), extractor=extractor)

    return build
