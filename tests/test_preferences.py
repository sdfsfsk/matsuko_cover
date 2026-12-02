"""Keep preferences in the AstrBot plugin data directory across upgrades."""

import asyncio
import json

import pytest
from matsuko_cover_under_test.main import MusicPlugin


@pytest.fixture
def preference_paths(tmp_path, monkeypatch):
    root = tmp_path / "astrbot-root"
    legacy = root / "data" / "user_preferences.json"
    legacy.parent.mkdir(parents=True)
    cwd = tmp_path / "unrelated-cwd"
    cwd.mkdir()
    monkeypatch.setenv("ASTRBOT_ROOT", str(root))
    monkeypatch.chdir(cwd)
    target = legacy.parent / "plugin_data" / "astrbot_plugin_matsuko_cover" / legacy.name
    return legacy, target


def new_plugin(enabled=True):
    plugin = MusicPlugin.__new__(MusicPlugin)
    plugin.enable_preference_learning = enabled
    plugin.user_preferences = {}
    plugin._pref_lock = asyncio.Lock()
    return plugin


@pytest.mark.asyncio
async def test_fresh_preferences_use_astrbot_root(preference_paths):
    legacy, target = preference_paths
    plugin = new_plugin()
    plugin._load_preferences()
    assert not target.exists()
    plugin.user_preferences["user"] = {"default_model_index": 2}
    await plugin._save_preferences()
    assert json.loads(target.read_text(encoding="utf-8")) == plugin.user_preferences
    assert not legacy.exists()


@pytest.mark.asyncio
async def test_legacy_read_only_migration_and_new_save(preference_paths):
    legacy, target = preference_paths
    original_bytes = '{"user": {"favorite_artist": "示例"}}'.encode()
    legacy.write_bytes(original_bytes)

    plugin = new_plugin()
    plugin._load_preferences()
    assert target.is_file()
    assert plugin.user_preferences == {"user": {"favorite_artist": "示例"}}
    assert json.loads(target.read_text(encoding="utf-8")) == plugin.user_preferences

    plugin.user_preferences["user"]["default_model_index"] = 3
    await plugin._save_preferences()
    assert legacy.read_bytes() == original_bytes
    reloaded = new_plugin()
    reloaded._load_preferences()
    assert reloaded.user_preferences == plugin.user_preferences


def test_existing_empty_plugin_file_beats_legacy(preference_paths):
    legacy, target = preference_paths
    legacy.write_text('{"user": {"default_model_index": 3}}', encoding="utf-8")
    target.parent.mkdir(parents=True)
    target.write_text("{}", encoding="utf-8")

    plugin = new_plugin()
    plugin._load_preferences()
    assert plugin.user_preferences == {}
    assert target.read_text(encoding="utf-8") == "{}"


@pytest.mark.parametrize("contents", ["{", "[]", '{"user":null}'])
def test_invalid_legacy_file_is_not_migrated(preference_paths, contents):
    legacy, target = preference_paths
    legacy.write_text(contents, encoding="utf-8")
    plugin = new_plugin()
    plugin._load_preferences()
    assert plugin.user_preferences == {}
    assert not target.exists()
    assert legacy.read_text(encoding="utf-8") == contents


@pytest.mark.asyncio
async def test_disabled_preferences_do_not_create_a_directory(preference_paths):
    legacy, target = preference_paths
    legacy.write_text('{"user": {"default_model_index": 3}}', encoding="utf-8")
    plugin = new_plugin(enabled=False)
    plugin._load_preferences()
    await plugin._save_preferences()
    assert plugin.user_preferences == {}
    assert not target.parent.exists()


@pytest.mark.asyncio
async def test_failed_serialization_preserves_current_file(preference_paths):
    _, target = preference_paths
    plugin = new_plugin()
    plugin.user_preferences = {"user": {"default_model_index": 2}}
    await plugin._save_preferences()
    previous = target.read_bytes()

    plugin.user_preferences["user"]["invalid"] = object()
    await plugin._save_preferences()
    assert target.read_bytes() == previous
    assert list(target.parent.iterdir()) == [target]
