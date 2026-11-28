"""Collect one search tab, then review companies and optionally score matches."""

import sys

from collector import linkedin
from scoring.delivery_review import review_run
from scoring.match_review import score_run


def postprocess_run(run_id, score_with_codex):
    review_result = review_run(run_id)
    if review_result:
        return review_result
    return score_run(run_id) if score_with_codex else 0


def main():
    return linkedin.main(postprocess=postprocess_run)


if __name__ == "__main__":
    sys.exit(main())
