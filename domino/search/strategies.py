"""Pure, lazy strategies in integer lattice coordinates."""
from itertools import combinations, product
from random import Random


def move(point, index, tick):
    return point[:index] + (tick,) + point[index+1:]


def endpoints(base, last):
    for i, (start, end) in enumerate(zip(base, last)):
        for tick in (0, end):
            if tick != start:
                yield move(base, i, tick)


def corners(last):
    yield from product(*[(0, n) if n else (0,) for n in last])


def offsets(start, end):
    # Fractions of each available span, plus the nearest admissible point.
    for denominator in (3, 2, 4, 8, 1):
        for target in (0, end):
            delta = target - start
            if delta:
                yield start + (1 if delta > 0 else -1) * max(1, abs(delta) // denominator)
    if start:
        yield start - 1
    if start < end:
        yield start + 1


def singles(base, last):
    for i, end in enumerate(last):
        for tick in offsets(base[i], end):
            yield move(base, i, tick)


def pairs(base, last):
    axes = [i for i, n in enumerate(last) if n]
    for i, j in combinations(axes, 2):
        for a in dict.fromkeys(offsets(base[i], last[i])):
            for b in dict.fromkeys(offsets(base[j], last[j])):
                yield move(move(base, i, a), j, b)


def grid(last, levels):
    ranges = [tuple(dict.fromkeys(n * i // (levels - 1) for i in range(levels))) for n in last]
    yield from product(*ranges)


def random_points(last, seed, count):
    rng = Random(seed)
    for _ in range(count):
        yield tuple(rng.randrange(n+1) for n in last)


def explore(base, last, spec):
    for p in endpoints(base, last):
        yield "boundary", p
    streams = {
        "single": singles(base, last), "corner": corners(last),
        "compound": pairs(base, last), "grid": grid(last, spec.budget.grid_levels),
        "random": random_points(last, spec.seed, spec.budget.evaluations),
    }
    while streams:
        for name in tuple(streams):
            p = next(streams[name], None)
            if p is None:
                del streams[name]
            else:
                yield name, p
