"""Instagram adapter tests — fixture/fake data only, no network.

The adapter's loader is injectable, so every test runs offline against
fake profiles/posts. No real handles, no instaloader calls.
"""

from datetime import datetime, timezone

import pytest

from instagram import (
    DEFAULT_HANDLES,
    InstaloaderAdapter,
    build_instagram_adapters,
    post_to_packet,
)

NOW = "2026-12-06T07:00:00+00:00"


class FakePost:
    def __init__(self, shortcode="DgDXoKGIuBG", caption="hello world",
                 date_utc=None, is_video=True, likes=100, comments=5):
        self.shortcode = shortcode
        self.caption = caption
        self.date_utc = date_utc or datetime(2026, 12, 5, 15, 4, 46,
                                             tzinfo=timezone.utc)
        self.is_video = is_video
        self.likes = likes
        self.comments = comments


class FakeProfile:
    def __init__(self, username, posts, is_private=False):
        self.username = username
        self._posts = posts
        self.is_private = is_private

    def get_posts(self):
        yield from self._posts


def _exc(name, message=""):
    return type(name, (Exception,), {})(message or name)


class FakeLoader:
    """username -> FakeProfile | Exception instance to raise."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def profile(self, username):
        self.calls.append(username)
        value = self.mapping[username]
        if isinstance(value, Exception):
            raise value
        return value


class Ctx:
    now = NOW


def test_post_to_packet_maps_real_fields():
    post = FakePost()
    packet = post_to_packet(post, "mittified", now=NOW)
    assert packet.platform == "instagram"
    assert packet.kind == "post"
    assert packet.creator_handle == "@mittified"
    assert packet.source_url == "https://www.instagram.com/p/DgDXoKGIuBG/"
    assert packet.text == "hello world"
    assert packet.captured_at == NOW
    assert packet.metrics["posted_at"] == "2026-12-05T15:04:46+00:00"
    assert packet.metrics["is_video"] is True
    assert packet.metrics["likes"] == 100
    assert packet.metrics["comments"] == 5
    assert packet.metrics["shortcode"] == "DgDXoKGIuBG"
    assert packet.packet_id.startswith("ig-")


def test_post_to_packet_id_is_stable_across_calls():
    post = FakePost()
    assert (post_to_packet(post, "mittified", now=NOW).packet_id
            == post_to_packet(post, "mittified", now=NOW).packet_id)


def test_post_to_packet_tolerates_missing_caption_and_date():
    post = FakePost(caption=None)
    post.date_utc = None
    packet = post_to_packet(post, "duckybhai", now=NOW)
    assert packet.text == ""
    assert packet.metrics["posted_at"] == ""


def test_poll_collects_posts_from_public_profiles():
    loader = FakeLoader({
        "mittified": FakeProfile("mittified",
                                 [FakePost("AAA"), FakePost("BBB")]),
        "duckybhai": FakeProfile("duckybhai", [FakePost("CCC")]),
    })
    adapter = InstaloaderAdapter(["mittified", "duckybhai"],
                                 max_posts_per_handle=10, loader=loader,
                                 sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(Ctx())
    assert len(packets) == 3
    assert [p.creator_handle for p in packets] == [
        "@mittified", "@mittified", "@duckybhai"]
    assert len({p.packet_id for p in packets}) == 3
    assert adapter.circuit_open is False


def test_poll_caps_posts_per_handle():
    loader = FakeLoader({
        "mittified": FakeProfile("mittified",
                                 [FakePost(f"P{i}") for i in range(5)]),
    })
    adapter = InstaloaderAdapter(["mittified"], max_posts_per_handle=2,
                                 loader=loader, sleep=lambda s: None,
                                 min_interval_s=0)
    assert len(adapter.poll(Ctx())) == 2


def test_poll_skips_private_profiles_and_records_them():
    loader = FakeLoader({
        "khabri2": FakeProfile("khabri2", [FakePost("AAA")],
                               is_private=True),
        "mittified": FakeProfile("mittified", [FakePost("BBB")]),
    })
    adapter = InstaloaderAdapter(["khabri2", "mittified"], loader=loader,
                                 sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(Ctx())
    assert len(packets) == 1
    assert packets[0].creator_handle == "@mittified"
    assert adapter.skipped_private == ["khabri2"]


def test_poll_skips_missing_profiles_without_tripping_breaker():
    loader = FakeLoader({
        "nosuchhandle": _exc("ProfileNotExistsException"),
        "mittified": FakeProfile("mittified", [FakePost("AAA")]),
    })
    adapter = InstaloaderAdapter(["nosuchhandle", "mittified"],
                                 loader=loader, sleep=lambda s: None,
                                 min_interval_s=0)
    assert len(adapter.poll(Ctx())) == 1
    assert adapter.skipped_missing == ["nosuchhandle"]
    assert adapter.circuit_open is False


def test_login_required_trips_circuit_breaker_and_stops_poll():
    loader = FakeLoader({
        "mittified": FakeProfile("mittified", [FakePost("AAA")]),
        "duckybhai": _exc("LoginRequiredException",
                          "Login required to access the posts"),
    })
    adapter = InstaloaderAdapter(["mittified", "duckybhai", "soomrosays"],
                                 loader=loader, sleep=lambda s: None,
                                 min_interval_s=0)
    # soomrosays must never be attempted once the breaker trips: the
    # loader has no entry for it, so a call would raise KeyError.
    packets = adapter.poll(Ctx())
    assert len(packets) == 1
    assert adapter.circuit_open is True
    assert "LoginRequiredException" in adapter.circuit_reason
    assert loader.calls == ["mittified", "duckybhai"]
    # Second poll is a no-op: the loader is never called again.
    assert adapter.poll(Ctx()) == []
    assert loader.calls == ["mittified", "duckybhai"]


def test_rate_limit_message_trips_circuit_breaker():
    loader = FakeLoader({
        "mittified": _exc("ConnectionException", "HTTP 429 Too Many Requests"),
    })
    adapter = InstaloaderAdapter(["mittified"], loader=loader,
                                 sleep=lambda s: None, min_interval_s=0)
    assert adapter.poll(Ctx()) == []
    assert adapter.circuit_open is True


def test_post_iteration_error_trips_breaker_but_keeps_prior_packets():
    class FailingProfile(FakeProfile):
        def get_posts(self):
            yield FakePost("AAA")
            raise _exc("TooManyRequestsException", "429")

    loader = FakeLoader({"mittified": FailingProfile("mittified", [])})
    adapter = InstaloaderAdapter(["mittified"], loader=loader,
                                 sleep=lambda s: None, min_interval_s=0)
    packets = adapter.poll(Ctx())
    assert len(packets) == 1
    assert adapter.circuit_open is True


def test_pacing_sleeps_between_handles():
    sleeps = []
    loader = FakeLoader({
        "mittified": FakeProfile("mittified", [FakePost("AAA")]),
        "duckybhai": FakeProfile("duckybhai", [FakePost("BBB")]),
    })
    adapter = InstaloaderAdapter(["mittified", "duckybhai"], loader=loader,
                                 sleep=sleeps.append, min_interval_s=2.0)
    adapter.poll(Ctx())
    # First fetch has no elapsed time to wait for; the gap before the
    # second handle must be slept.
    assert sleeps == [pytest.approx(2.0, abs=0.05)]


def test_build_adapters_parses_config_handles():
    import configparser

    cfg = configparser.ConfigParser()
    cfg.read_dict({"mirrors": {
        "instagram": "mittified, @duckybhai , soomrosays"}})
    adapters = build_instagram_adapters(cfg)
    assert len(adapters) == 1
    assert adapters[0].surface == "instagram"
    assert adapters[0].handles == ["mittified", "duckybhai", "soomrosays"]


def test_build_adapters_empty_config_builds_none():
    import configparser

    cfg = configparser.ConfigParser()
    cfg.read_dict({"mirrors": {"instagram": ""}})
    assert build_instagram_adapters(cfg) == []
    cfg2 = configparser.ConfigParser()
    assert build_instagram_adapters(cfg2) == []


def test_default_handles_are_the_verified_public_set():
    assert DEFAULT_HANDLES == ("mittified", "duckybhai", "soomrosays")
