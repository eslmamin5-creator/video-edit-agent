"""Test helpers that stand in for a real user turn: present, then record the user's words.

Only unit tests may do this. A real acceptance run waits for the real user."""
from __future__ import annotations

from video_edit_agent.creative_motion import review as rv

QUOTE = "looks good to me (test user)"


def user_approve(cdir, ws, sha, ref):
    rv.moment_action(cdir, ws, sha, ref, "present")
    return rv.moment_action(cdir, ws, sha, ref, "approve", user_quote=QUOTE)


def user_grant(cdir, ws, sha):
    return rv.grant_full_review(cdir, ws, sha, user_quote=QUOTE)


def user_full_approve(cdir, ws, sha, version=None):
    rv.present_full_review(cdir, ws, sha, version)
    return rv.approve_full_review(cdir, ws, sha, version, user_quote=QUOTE)


def decide_captions(cdir, decision="EXCLUDE"):
    return rv.set_caption_decision(cdir, decision, "test: no captions requested")


def caption_action(cdir, ref, action, **kw):
    """A caption action as the user's turn would produce it: shown first, then answered in their own words."""
    if action in ("approve", "approve-all") and rv.captions_active(cdir):
        rv.present_captions(cdir)
    if action != "reset":
        kw.setdefault("user_quote", QUOTE)
    return rv.caption_action(cdir, ref, action, **kw)
