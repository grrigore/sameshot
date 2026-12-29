"""The project was VidPrompt before its launch. An install configured then keeps working."""
import json

from sameshot import config, secrets


def test_new_setting_wins_and_old_spelling_is_a_fallback(monkeypatch):
    monkeypatch.delenv("SAMESHOT_IMAGE_MODEL", raising=False)
    monkeypatch.setenv("VIDPROMPT_IMAGE_MODEL", "old/model")
    assert config.get("SAMESHOT_IMAGE_MODEL", "default") == "old/model"
    monkeypatch.setenv("SAMESHOT_IMAGE_MODEL", "new/model")
    assert config.get("SAMESHOT_IMAGE_MODEL", "default") == "new/model"
    monkeypatch.delenv("VIDPROMPT_IMAGE_MODEL")
    monkeypatch.delenv("SAMESHOT_IMAGE_MODEL")
    assert config.get("SAMESHOT_IMAGE_MODEL", "default") == "default"


def test_keys_saved_under_the_old_name_are_still_found(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "keychain_available", lambda: False)
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / ".sameshot" / "keys.json")
    monkeypatch.setattr(secrets, "LEGACY_FALLBACK", tmp_path / ".vidprompt" / "keys.json")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    secrets.LEGACY_FALLBACK.parent.mkdir()
    secrets.LEGACY_FALLBACK.write_text(json.dumps({"OPENROUTER_API_KEY": "sk-or-v1-old"}))
    assert secrets.resolve("OPENROUTER_API_KEY") == "sk-or-v1-old"

    secrets.save("OPENROUTER_API_KEY", "sk-or-v1-new")      # written to the new place only
    assert secrets.resolve("OPENROUTER_API_KEY") == "sk-or-v1-new"
    secrets.forget("OPENROUTER_API_KEY")                     # and forgotten in both
    assert secrets.resolve("OPENROUTER_API_KEY") == ""
