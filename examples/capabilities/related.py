"""Rank unselected records by direct and two-hop wiki references, in either direction."""

import json
import sys
from collections import Counter


def related(case):
    edges = [set(row) for row in case["edges"]]
    for i, row in enumerate(edges):
        for other in row:
            edges[other].add(i)
    score = Counter()
    for seed in case["seeds"]:
        for neighbor in edges[seed]:
            score[neighbor] += 4
            score.update(edges[neighbor])
    for seed in case["seeds"]:
        score.pop(seed, None)
    return [index for index, _ in sorted(score.items(), key=lambda p: (-p[1], p[0]))[:10]]


if __name__ == "__main__":
    print(json.dumps([related(entry) for entry in json.load(sys.stdin)]))
