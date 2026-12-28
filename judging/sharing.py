"""Sharing things out evenly. There are only numbers and lists here: what they stand for, such as teams and rooms, is known where
this is used."""

from itertools import islice
from math import inf


def spread(many: int, weights, most=None) -> list[int]:
    """How many of so many things each one gets: as many for its weight as the others, but no more than its own most (None: as many
    as there are). What fits nowhere is left out."""
    got = [0] * len(weights)
    for _ in range(many):
        free = [n for n, weight in enumerate(weights) if weight and (most is None or most[n] is None or got[n] < most[n])]
        if not free:
            break
        got[min(free, key=lambda n: got[n] / weights[n])] += 1
    return got


def cut(things: list, many: int) -> list[list]:
    """So many pieces of a list, one after another. Each is as long as the others, or one longer."""
    size, longer = divmod(len(things), many)
    ends = [n * size + min(n, longer) for n in range(many + 1)]
    return [things[start:end] for start, end in zip(ends, ends[1:])]


def linked(things: list, groups) -> list[list]:
    """The things in lists of their own, but all of one group are in one list, and so are groups that have a thing in common."""
    of = {thing: {thing} for thing in things}
    for group in groups:
        together = set().union(*(of[thing] for thing in group))
        of |= dict.fromkeys(together, together)
    lists, done = [], set()
    for thing in things:
        if thing not in done:
            lists.append([other for other in things if other in of[thing]])
            done |= of[thing]
    return lists


def joined(lists: list[list], most: int) -> list[list]:
    """These lists, or fewer: as long as there are more than this, two short ones that are next to each other become one."""
    lists = list(lists)
    while len(lists) > max(most, 1):
        n = min(range(len(lists) - 1), key=lambda n: len(lists[n]) + len(lists[n + 1]))
        lists[n:n + 2] = [lists[n] + lists[n + 1]]
    return lists


def in_parts(lists: list[list], many: int) -> list[list]:
    """What is in these lists, in so many parts that are about as long as each other. There are never more parts than things.

    A part is a list, or a piece of one where there are more parts than lists. Where there are fewer, each part gets as many whole
    lists as the others, and what is in the lists that are left over is cut into a piece for each.
    """
    lists = [one for one in lists if one]
    lengths = [len(one) for one in lists]
    if many >= len(lists):
        return [piece for one, pieces in zip(lists, spread(many, lengths, most=lengths)) for piece in cut(one, pieces)]
    each, over = divmod(len(lists), many)
    left_over = set(sorted(range(len(lists)), key=lambda n: lengths[n])[:over])  # the shortest ones
    whole = [one for n, one in enumerate(lists) if n not in left_over]
    parts = [[thing for one in whole[n * each:(n + 1) * each] for thing in one] for n in range(many)]
    rest, longer = [thing for n in sorted(left_over) for thing in lists[n]], [0] * many
    for _ in rest:
        longer[min(range(many), key=lambda n: len(parts[n]) + longer[n])] += 1
    pieces = iter(rest)
    return [part + list(islice(pieces, more)) for part, more in zip(parts, longer)]


def cheapest(costs: list[list[int]]) -> list[int]:
    """Which seat each one takes, so that all of them together cost as little as possible. costs: for each one, what every seat costs
    them. There are as many seats as people, or more.

    This is the Hungarian method. One after another gets a seat, and whoever sits there already moves on where that is cheaper.
    Seat 0 and person 0 stand for "nobody yet", so all the numbers in here are one higher than those outside.
    """
    seats = len(costs[0]) if costs else 0
    of_person, of_seat = [0] * (len(costs) + 1), [0] * (seats + 1)  # what is taken off the costs, so that the best seats cost nothing
    sits_at = [0] * (seats + 1)  # who has the seat
    for person in range(1, len(costs) + 1):
        sits_at[0], seat = person, 0
        least, before, looked_at = [inf] * (seats + 1), [0] * (seats + 1), [False] * (seats + 1)
        while sits_at[seat]:
            looked_at[seat], mover, step, best = True, sits_at[seat], inf, 0
            for other in range(1, seats + 1):
                if looked_at[other]:
                    continue
                cost = costs[mover - 1][other - 1] - of_person[mover] - of_seat[other]
                if cost < least[other]:
                    least[other], before[other] = cost, seat
                if least[other] < step:
                    step, best = least[other], other
            for other in range(seats + 1):
                if looked_at[other]:
                    of_person[sits_at[other]] += step
                    of_seat[other] -= step
                else:
                    least[other] -= step
            seat = best
        while seat:
            sits_at[seat] = sits_at[before[seat]]
            seat = before[seat]
    taken = {person: seat - 1 for seat, person in enumerate(sits_at) if seat and person}
    return [taken[person] for person in range(1, len(costs) + 1)]
