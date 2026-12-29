"""Where each thing lies on the landscape, by what it is about, and which threads they fall into."""

import re
from collections import Counter
from typing import NamedTuple

import networkx as nx
import numpy as np

APART = 20
"""How far apart two dots come to lie at the least."""
NEAR, SAME = 7, 0.55
"""How many likenesses a thing keeps, and what the strongest weighs beside a tie of 1."""
HOLD = 30
"""How hard a thing stays where the last drawing had it, so that the map does not creep from one drawing to the next."""
STAYS = 1.5
"""How much more a tie counts where the last drawing had both ends in one thread, so that a day's changes do not cut every thread anew."""
FINENESS = 1.9
"""How fine the threads are cut: finer splits subjects, coarser merges them."""
WORD = re.compile(r"[a-z][a-z-]{2,}")


class Was(NamedTuple):
    """Where the last drawing had a thing; None of either where it had none."""
    at: list[float] | None = None
    thread: int | None = None


class Placed(NamedTuple):
    at: list[list[float]]
    thread: list[int]
    words: list[list[str]]
    """The commonest words of each thread that are its own."""


Tie = tuple[int, int, float]


def place(texts: list[str], ties: list[Tie], was: list[Was], skip: set[str]) -> Placed:
    """A place and a thread for each text; `ties` says which hang together on record, and how strongly.
    `skip` holds the words that say nothing of a subject."""
    n = len(texts)
    if not n:
        return Placed([], [], [])
    bags = [Counter(w for w in WORD.findall(t.lower()) if w not in skip) for t in texts]
    near, likes = likenesses(bags)
    both = likes + ties
    thread = threads(n, both, [w.thread for w in was])
    rng = np.random.default_rng(3)  # a drawing of the same things is the same drawing
    known = np.array([w.at is not None for w in was])
    if known.sum() > n / 2:  # a new thing starts among what it is most like
        start = np.array([w.at or np.mean([was[j].at for j in near[i] if known[j]] or [[0, 0]], axis=0) + rng.normal(0, 20, 2)
                          for i, w in enumerate(was)], float)
        at = settle(n, both, thread, start, 60, np.where(known, HOLD, 0))
    else:
        ring = np.array(thread) / (max(thread) + 1) * 2 * np.pi
        at = settle(n, both, thread, np.stack([np.cos(ring), np.sin(ring)], 1) * 350 + rng.normal(0, 40, (n, 2)), 260, np.zeros(n))
    return Placed(at.round(1).tolist(), thread, own_words(bags, thread))


def likenesses(bags: list[Counter[str]]) -> tuple[np.ndarray, list[Tie]]:
    """For each thing those it is most like, and a tie to each, the stronger the more alike."""
    n = len(bags)
    sim = likeness(bags)
    np.fill_diagonal(sim, -1)
    near = np.argsort(-sim, axis=1)[:, :min(NEAR, n - 1)]
    best = np.take_along_axis(sim, near, 1)
    lo, hi = (np.quantile(best, 0.05), np.quantile(best, 0.98)) if best.size else (0, 1)
    wide = max(hi - lo, 1e-9)
    pairs = sorted({(min(i, int(j)), max(i, int(j))) for i in range(n) for j in near[i]})
    return near, [(i, j, float(np.clip((sim[i, j] - lo) / wide, 0.05, 1)) * SAME * (1 if i in near[j] and j in near[i] else 0.5)) for i, j in pairs]


def likeness(bags: list[Counter[str]]) -> np.ndarray:
    """How alike each two are in the words they use, a rare word counting most: 1 is the same, 0 shares none."""
    held = Counter(w for bag in bags for w in bag)
    column = {w: i for i, w in enumerate(w for w, c in held.items() if 1 < c < 0.4 * len(bags))}
    v = np.zeros((len(bags), len(column)), np.float32)
    for row, bag in zip(v, bags):
        for w in bag.keys() & column.keys():
            row[column[w]] = (1 + np.log(bag[w])) * np.log(len(bags) / held[w])
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    return v @ v.T


def threads(n: int, ties: list[Tie], was: list[int | None]) -> list[int]:
    """What hangs together, the biggest thread first."""
    g = nx.Graph()
    g.add_nodes_from(range(n))
    for i, j, w in ties:
        if was[i] is not None and was[j] is not None:
            w *= STAYS if was[i] == was[j] else 1 / STAYS
        g.add_edge(i, j, weight=w + (g[i][j]["weight"] if g.has_edge(i, j) else 0))
    found = sorted(nx.community.louvain_communities(g, resolution=FINENESS, seed=5), key=lambda c: (-len(c), min(c)))
    return [k for _, k in sorted((i, k) for k, c in enumerate(found) for i in c)]


def settle(n: int, ties: list[Tie], thread: list[int], at: np.ndarray, steps: int, held: np.ndarray) -> np.ndarray:
    """Ties pull, things push apart, each thread keeps together, and a thing stays by its start as hard as `held` says."""
    a, b = (np.array([t[k] for t in ties], int) for k in (0, 1))
    pull = np.array([t[2] * 4.5 for t in ties], np.float32)[:, None]
    group, at, held = np.array(thread), at.astype(np.float32), held.astype(np.float32)[:, None]
    apart = np.where(group[:, None] == group[None], 1, 3.6).astype(np.float32)
    mean = (group[None] == np.arange(group.max() + 1)[:, None]).astype(np.float32)
    mean /= mean.sum(1, keepdims=True)
    first = at

    def between() -> np.ndarray:
        far = (at ** 2).sum(1)
        return np.maximum(far[:, None] + far[None] - 2 * at @ at.T, 0)

    def pushed(w: np.ndarray) -> np.ndarray:  # what weight w between each two adds up to for each thing, along the line between them
        return at * w.sum(1, keepdims=True) - w @ at

    for step in range(steps):
        far = between() + 40
        move = pushed((far < 300 ** 2) * apart / far) * 560 - at * 0.32 + ((mean @ at)[group] - at) * 2.6 + (first - at) * held
        along = (at[b] - at[a]) * pull
        np.add.at(move, a, along)
        np.add.at(move, b, -along)
        size = np.linalg.norm(move, axis=1, keepdims=True) + 1e-9
        at = at + move / size * np.minimum(size * 0.09, 24 * (1 - step / steps) * (steps / 260) + 0.3)
    for _ in range(80):  # no two dots on one another
        far = np.sqrt(between()) + 1e-3
        short = np.where(far < APART, APART - far, 0)
        np.fill_diagonal(short, 0)
        at = at + 0.25 * pushed(short / far)
    return at


def own_words(bags: list[Counter[str]], thread: list[int]) -> list[list[str]]:
    everywhere = Counter(w for bag in bags for w in bag)
    out = []
    for k in range(max(thread) + 1):
        inside = [bag for bag, x in zip(bags, thread) if x == k]
        here = Counter(w for bag in inside for w in bag)
        told = sorted(here, key=lambda w: (-here[w] / len(inside) * np.log(len(bags) / everywhere[w]), w))
        out.append([w for w in told if here[w] > 1 and "-" not in w][:3])
    return out
