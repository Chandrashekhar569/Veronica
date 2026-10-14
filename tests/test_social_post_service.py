"""Offline tests for posting a video to Facebook / YouTube / X (no network, no browser)."""

import threading

import pytest

from veronica.content import social_post_service as sp


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(sp, "_LOG_PATH", tmp_path / "log.json")
    monkeypatch.setattr(sp, "_pending", None)
    monkeypatch.setattr(sp, "_job", {})
    monkeypatch.setattr(sp, "facebook_page_name", lambda page="": {"storyvault": "The Story Vault"}.get(page, "A. cs tech"))
    monkeypatch.setattr(sp, "_is_short", lambda video, max_s: True)
    posted = []
    monkeypatch.setattr(sp, "post_to_x", lambda text: posted.append(("x", text)) or "https://x/1")
    monkeypatch.setattr(sp, "post_to_facebook",
                        lambda v, t, d, f, thumb=None, page="": posted.append(("facebook", f, thumb and thumb.name))
                        or "https://fb/1")
    from veronica.content import shorts_service

    monkeypatch.setattr(shorts_service, "upload_video_to_youtube",
                        lambda v, t, d, vis, thumb=None: posted.append(("youtube", vis, thumb and thumb.name))
                        or "https://yt/1")
    # Run the background job inline so the test can check what was posted.
    monkeypatch.setattr(threading, "Thread", lambda target, args, **kw: type(
        "T", (), {"start": lambda self: target(*args)})())
    return posted


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "my_clip.mp4"
    path.write_bytes(b"\x00" * 2048)
    return path


def test_prepare_never_posts(isolated, video):
    out = sp.prepare_video_post.invoke({"video": str(video), "platforms": "both"})
    assert out["status"] == "needs_confirmation"
    assert out["title"] == "my clip"
    assert any("Facebook Page 'A. cs tech' as a reel" in w for w in out["post_to"])
    assert isolated == []


def test_confirm_without_prepare_is_refused():
    assert "error" in sp.confirm_video_post.invoke({"approve": True})


def test_decline_cancels_and_posts_nothing(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook"})
    assert sp.confirm_video_post.invoke({"approve": False})["status"] == "cancelled"
    assert isolated == []
    assert "error" in sp.confirm_video_post.invoke({"approve": True})  # nothing left to approve


def test_approve_posts_both_and_logs(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "both", "youtube_visibility": "unlisted"})
    assert sp.confirm_video_post.invoke({"approve": True})["status"] == "started"
    assert isolated[:2] == [("facebook", "reel", None), ("youtube", "unlisted", None)]
    assert isolated[2][0] == "x"
    job = sp.video_post_status.invoke({})["job"]
    assert job["status"] == "done"
    assert job["results"]["facebook"]["url"] == "https://fb/1"


def test_already_posted_is_skipped_unless_forced(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook"})
    sp.confirm_video_post.invoke({"approve": True})
    again = sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook"})
    assert again["status"] == "already_posted"
    forced = sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook", "force": True})
    assert forced["status"] == "needs_confirmation"


def test_stale_confirmation_is_refused(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook"})
    sp._pending["created"] -= sp._PENDING_TTL_S + 1
    assert "error" in sp.confirm_video_post.invoke({"approve": True})
    assert isolated == []


@pytest.mark.parametrize("args", [
    {"platforms": "instagram"},
    {"facebook_format": "story"},
    {"youtube_visibility": "secret"},
])
def test_bad_arguments(video, args):
    assert "error" in sp.prepare_video_post.invoke({"video": str(video), **args})


def test_missing_file():
    assert "error" in sp.prepare_video_post.invoke({"video": "D:/nope/missing.mp4"})


def test_thumbnail_next_to_video_is_used(isolated, video):
    video.with_name("thumbnail.jpg").write_bytes(b"jpg")
    out = sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook"})
    assert out["thumbnail"] == "thumbnail.jpg"
    sp.confirm_video_post.invoke({"approve": True})
    assert isolated[0] == ("facebook", "reel", "thumbnail.jpg")


def test_missing_thumbnail_is_an_error(video):
    out = sp.prepare_video_post.invoke({"video": str(video), "thumbnail": "D:/nope/cover.jpg"})
    assert "error" in out


def test_x_shares_both_links_after_upload(isolated, video):
    out = sp.prepare_video_post.invoke({"video": str(video), "platforms": "both"})
    assert any("X" in w for w in out["post_to"])
    sp.confirm_video_post.invoke({"approve": True})
    platform, text = isolated[-1]
    assert platform == "x"
    assert text == "my clip\n\n▶ YouTube: https://yt/1\nFacebook: https://fb/1"
    assert sp.video_post_status.invoke({})["job"]["results"]["x"]["url"] == "https://x/1"


def test_x_only_when_video_is_already_up(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "both", "share_on_x": False})
    sp.confirm_video_post.invoke({"approve": True})
    out = sp.prepare_video_post.invoke({"video": str(video), "platforms": "both"})
    assert out["status"] == "needs_confirmation"
    sp.confirm_video_post.invoke({"approve": True})
    assert isolated[-1][0] == "x" and "https://yt/1" in isolated[-1][1]
    assert sp.prepare_video_post.invoke({"video": str(video), "platforms": "both"})["status"] == "already_posted"


def test_x_can_be_turned_off(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook", "share_on_x": False})
    sp.confirm_video_post.invoke({"approve": True})
    assert [p for p, *_ in isolated] == ["facebook"]


def test_x_text_fits_280_chars():
    long_link = "https://www.youtube.com/shorts/" + "a" * 200
    text = sp.x_post_text("word " * 100, {"youtube": long_link, "facebook": long_link})
    links_extra = 2 * (len(long_link) - sp._X_LINK_CHARS)
    assert len(text) - links_extra <= 280
    assert text.count("\n") == 3


def test_x_skipped_when_no_link_was_captured(isolated, video, monkeypatch):
    from veronica.content import shorts_service

    monkeypatch.setattr(shorts_service, "upload_video_to_youtube",
                        lambda *a, **kw: "uploaded (link not captured)")
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "youtube"})
    sp.confirm_video_post.invoke({"approve": True})
    assert sp.video_post_status.invoke({})["job"]["results"]["x"]["status"] == "skipped"
    assert not any(p == "x" for p, *_ in isolated)


def test_story_vault_page_is_separate(isolated, video):
    sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook", "share_on_x": False})
    sp.confirm_video_post.invoke({"approve": True})
    out = sp.prepare_video_post.invoke({"video": str(video), "platforms": "facebook",
                                        "facebook_page": "storyvault", "share_on_x": False})
    assert out["status"] == "needs_confirmation"  # posted on the main Page only, so not skipped here
    assert any("Facebook Page 'The Story Vault'" in w for w in out["post_to"])
    assert sp._pending["facebook_page"] == "storyvault"


def test_fb_page_env_names(monkeypatch):
    import sys
    import types

    monkeypatch.setitem(sys.modules, "hf_service", types.SimpleNamespace(_ensure_env=lambda: None))
    monkeypatch.setenv("FB_STORYVAULT_PAGE_ID", "123")
    monkeypatch.setenv("FB_STORYVAULT_PAGE_TOKEN", "tok")
    assert sp._fb_env("Story Vault")[:2] == ("123", "tok")
    assert sp._fb_page_key("main") == ""
