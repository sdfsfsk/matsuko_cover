"""Check SoulX command overrides without modifying plugin-wide settings."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from matsuko_cover_under_test import main
from test_selection import FakeEvent


@pytest.mark.parametrize(
    ("text", "positional", "override"),
    [
        ("歌名 -3", ["歌名", "-3"], None),
        ("--seed 0 歌名 -3", ["歌名", "-3"], 0),
        ("歌名 --seed=4294967295", ["歌名"], 4294967295),
        ("歌名 --random -3", ["歌名", "-3"], "random"),
    ],
)
def test_seed_options_preserve_positional_arguments(text, positional, override):
    assert main._parse_svcvc_seed_options(text.split()) == (positional, override)


@pytest.mark.parametrize(
    "text",
    [
        "--seed",
        "--seed=hello",
        "--seed -1",
        "--seed 4294967296",
        "--seed 0 --random",
        "--random --seed=5",
        "--random --random",
        "--random=7",
    ],
)
def test_invalid_seed_options_are_rejected(text):
    with pytest.raises(ValueError, match="--seed|--random"):
        main._parse_svcvc_seed_options(text.split())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured_random", "override", "expected_seed", "expected_random"),
    [
        (False, None, 42, False),
        (True, None, 678, True),
        (True, 0, 0, False),
        (True, 4294967295, 4294967295, False),
        (False, "random", 678, True),
    ],
)
async def test_soulx_backend_receives_seed_and_cache_mode(
    monkeypatch, configured_random, override, expected_seed, expected_random
):
    @asynccontextmanager
    async def get_client(_):
        yield object()

    plugin = main.MusicPlugin.__new__(main.MusicPlugin)
    plugin.svcvc_seed = 42
    plugin.svcvc_random_seed = configured_random
    plugin.svcvc_prompt_vocal_sep = False
    plugin.svcvc_target_vocal_sep = False
    plugin.svcvc_target_separation = "none"
    plugin.svcvc_auto_shift = True
    plugin.svcvc_auto_mix_acc = True
    plugin.svcvc_n_step = 32
    plugin.svcvc_cfg = 1.0
    plugin.inference_timeout = 60
    plugin._get_engine_base_url = lambda _: "http://localhost"
    plugin._get_gradio_client = get_client
    plugin._effective_key_shift = lambda _, shift: shift
    plugin._get_svcvc_msst_kwargs = lambda _: {}
    plugin._async_predict = AsyncMock(return_value=("out.wav", False))
    monkeypatch.setattr(main.secrets, "randbelow", lambda _: 678)

    result = await plugin._predict_cover(
        FakeEvent(), "svcvc", "in.wav", "voice", -3, seed_override=override
    )
    kwargs = plugin._async_predict.await_args.kwargs
    assert result == ("out.wav", False, expected_seed)
    assert kwargs["seed"] == expected_seed
    assert kwargs["random_seed"] is expected_random
    assert kwargs["pitch_shift"] == -3
    assert (plugin.svcvc_seed, plugin.svcvc_random_seed) == (42, configured_random)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "override", "pitch"),
    [
        ("本地翻唱 音色 svcvc --seed=0 -2", 0, -2),
        ("本地翻唱 音色 svcvc --random", "random", None),
    ],
)
async def test_local_cover_forwards_seed(text, override, pitch):
    plugin = main.MusicPlugin.__new__(main.MusicPlugin)
    plugin.enable_local_audio_cover = True
    plugin.default_api_type = "rvc"
    plugin.default_key_shift = 0
    plugin._is_engine_enabled = lambda _: True
    plugin._extract_audio_from_event = AsyncMock(return_value="audio.wav")
    plugin._execute_local_cover = AsyncMock()
    event = FakeEvent(text)

    assert [part async for part in plugin.local_audio_cover_cmd(event)] == []
    plugin._execute_local_cover.assert_awaited_once_with(
        event, "audio.wav", "音色", api_type="svcvc", key_shift=pitch, seed_override=override
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("override", "configured_random", "seed", "label"),
    [(0, True, 0, "固定"), ("random", False, 678, "随机")],
)
async def test_completion_reports_the_request_seed(
    tmp_path, override, configured_random, seed, label
):
    plugin = main.MusicPlugin.__new__(main.MusicPlugin)
    plugin.svcvc_random_seed = configured_random
    plugin.enable_send_file = False
    plugin._register_active_task = lambda *_: True
    plugin._bind_active_asyncio_task = plugin._finish_active_task = lambda _: None
    plugin._send_cover_result = AsyncMock()
    output = tmp_path / "out.wav"
    output.touch()
    plugin._predict_cover = AsyncMock(return_value=(str(output), False, seed))
    event = FakeEvent()

    await plugin._send_song(
        event, {"name": "歌名", "id": 1}, "voice", -3, "svcvc", seed_override=override
    )
    assert plugin._predict_cover.await_args.kwargs["seed_override"] == override
    assert f"{seed}（{label}）" in event.sent[0].get_plain_text()
