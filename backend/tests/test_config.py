from app.config import Settings


def test_settings_have_safe_defaults():
    s = Settings(_env_file=None)
    assert s.grobid_url == "http://localhost:8070"
    assert s.anthropic_api_key == ""
