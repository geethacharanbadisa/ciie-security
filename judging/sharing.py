"""Sharing things out evenly. There are only numbers and lists here: what they stand for, such as teams and rooms, is known where
this is used."""

from functools import cache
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


def stretches(places: list[int], many: int, groups: int, apart: int = 2) -> list[tuple[int, int, int, int]]:
    """Where so many groups work who share so many things. The places for these things, such as rooms, stand in a row, and each number
    says how many fit there. The answer: [(the first place, the one after the last, how many groups work there, how many things they share)].

    All groups have about as many things: the most and the fewest are never further apart than this. As few groups as possible need more
    than one place, and then it is one next to the other. There are never more groups than things.
    """
    groups = min(groups, many)
    if not groups:
        return []
    few, more = many // groups, -(-many // groups)
    best, extra = [], len(places)  # extra: how many places the groups have, all together, besides one for each
    for width in range(more - few, max(apart, more - few) + 1):
        for low in range(max(more - width, 1), few + 1):
            if extra and (found := _with_fewer(extra, places, many, groups, low, low + width)):
                best, extra = found
    shares = spread(many, [some for _, _, some, _ in best], most=[most for *_, most in best])
    return [(first, end, some, share) for (first, end, some, _), share in zip(best, shares)]


def _with_fewer(extra, places, many, groups, low, high) -> tuple[list, int] | None:
    """The same with fewer extra places than this, if each group has from low to high things. The last number says how many fit then."""

    def ways(first, left, spare):
        """[(the end of a stretch that begins here, how many groups work there, how many things they can have)], the simplest first."""
        fit = 0
        for end in range(first + 1, min(first + 1 + spare, len(places)) + 1):
            before, fit = fit, fit + places[end - 1]
            for some in range(before // high + 1, min(fit // low, left) + 1):  # with fewer groups nobody would need the last place
                yield end, some, min(fit, some * high)

    @cache
    def most(first, left, spare) -> float:
        """How many things fit from this place on, for the groups that are left."""
        if not left or first == len(places):
            return -inf if left else 0
        used = (fit + most(end, left - some, spare - (end - first - 1)) for end, some, fit in ways(first, left, spare))
        return max(most(first + 1, left, spare), max(used, default=-inf))

    spare = next((spare for spare in range(extra) if most(0, groups, spare) >= many), None)
    if spare is None:
        return None
    found, first, extra = [], 0, spare
    while groups:
        for end, some, fit in ways(first, groups, spare):
            if fit + most(end, groups - some, spare - (end - first - 1)) >= many:
                found.append((first, end, some, fit))
                first, groups, spare, many = end, groups - some, spare - (end - first - 1), many - fit
                break
        else:
            first += 1  # nobody needs this place
    return found, extra


def in_parts(lists: list[list], many: int, apart: int = 2) -> list[list]:
    """What is in these lists, in so many parts that are about as long as each other: no further apart than this. As many of them as
    possible are a whole list or a piece of one, and the others are from lists next to each other. There are never more parts than things."""
    lists = [one for one in lists if one]
    lengths = [len(one) for one in lists]
    return [part for first, end, some, _ in stretches(lengths, sum(lengths), many, apart)
            for part in cut([thing for one in lists[first:end] for thing in one], some)]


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
