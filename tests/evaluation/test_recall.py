"""Plain questions must keep finding the right record. Scores may rise; they may not fall."""

import json
from pathlib import Path

import pytest

from scripts.evaluate_recall import evaluate

SAMPLE = Path(__file__).parent / "recall"


@pytest.mark.asyncio
async def test_plain_questions_find_the_right_record_first():
    corpus = json.loads((SAMPLE / "corpus.json").read_text(encoding="utf-8"))
    questions = json.loads((SAMPLE / "questions.json").read_text(encoding="utf-8"))
    report = await evaluate(corpus, questions, 1500, False)
    assert report["all"]["right_record_first"] >= 0.85
    assert report["all"]["in_top_3"] >= 0.95
    assert int(report["says_it_does_not_know"][0]) >= 5  # of 6 questions with no answer
    assert report["answer_tokens_max"] <= 1500
