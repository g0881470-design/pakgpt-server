"""Tests for the FC-103 self-launch guard (2026-12-14).

A statement/question about PakGPT ITSELF — its Play Store launch or
arrival — is conversational, NEVER research. Live bug: "I launched you
soon on Play Store" returned an irrelevant SoonPlay research dump
(Tavily). The detector requires BOTH a self-reference AND a self-topic.
"""
import pytest

from app import identity
from app.pipeline import run


POSITIVE = [
    "I launched you soon on Play Store",
    "I will launch you on Play Store soon",
    "tum Play Store par kab aaoge?",
    "maine tumhe Play Store par launch karna hai",
    "you will be on Play Store",
    "PakGPT Play Store par kab launch hoga?",
    "tum kab launch ho rahe ho?",
    "I am launching you on Play Store",
]

NEGATIVE = [
    "When will the new iPhone launch?",
    "What is the Play Store?",
    "You launched a new phone?",
    "How do I publish an app on Play Store?",
    "Mujhe Play Store se app download karni hai",
    "Tumhe kis ne banaya?",
    "Mount Everest ki unchai kitni hai?",
]


@pytest.mark.parametrize("message", POSITIVE)
def test_detect_self_launch_positive(message):
    assert identity.detect_self_launch(message) is True


@pytest.mark.parametrize("message", NEGATIVE)
def test_detect_self_launch_negative(message):
    assert identity.detect_self_launch(message) is False


@pytest.mark.parametrize("message,lang", [
    ("I launched you soon on Play Store", "en"),
    ("I will launch you on Play Store soon", "en"),
    ("you will be on Play Store", "en"),
    ("tum Play Store par kab aaoge?", "ur-Latn"),
    ("maine tumhe Play Store par launch karna hai", "ur-Latn"),
    ("PakGPT Play Store par kab launch hoga?", "ur-Latn"),
    ("tum kab launch ho rahe ho?", "ur-Latn"),
])
def test_pipeline_self_launch_no_research_dump(message, lang):
    out = run(message, lang, [])
    text = out["answer"]
    assert "SoonPlay" not in text
    assert "Tavily" not in text
    assert "Source:" not in text
    assert "Jiyi" not in text
    assert "Play Store" in text or "launch" in text
    if lang == "en":
        assert "Play Store" in text
    else:
        assert "Play Store" in text or "launch" in text


def test_pipeline_self_launch_negative_controls_not_swallowed():
    # A real launch question and a Play Store definition must NOT get
    # the self-launch reply (locally they fall to the honest limit or
    # KB, but never to the self-launch pool).
    for message in ["When will the new iPhone launch?", "What is the Play Store?"]:
        out = run(message, "en", [])
        text = out["answer"]
        assert "I'm coming to the Play Store" not in text
        assert "launch is being prepared" not in text
