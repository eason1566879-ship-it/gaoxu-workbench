"""Protocol fixtures for review generation, separate from later model calls."""
import json


def review_answer(text):
    return json.dumps(dict(kind='answer', answer=text), ensure_ascii=False)


def review_opinion(text):
    return json.dumps(dict(kind='review', items=[dict(id='review-1', nature='style', observation=text,
        action='调整表达并保留原意', location='', evidence=[], basis=[])]), ensure_ascii=False)
