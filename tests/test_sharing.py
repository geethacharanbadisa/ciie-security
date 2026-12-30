"""Sharing things out evenly, with nothing but numbers and lists."""

import random
from itertools import permutations
from math import ceil

from judging.sharing import cheapest, cut, in_parts, joined, linked, spread, stretches


def lengths(lists) -> list[int]:
    return [len(one) for one in lists]


def test_everyone_gets_about_as_many():
    assert spread(10, [1, 1, 1]) == [4, 3, 3] and spread(0, [1, 1]) == [0, 0] and spread(5, []) == []
    assert spread(9, [2, 1]) == [6, 3]  # twice the weight, twice as many
    assert spread(10, [1, 1, 1], most=[2, None, 3]) == [2, 5, 3]
    assert spread(10, [1, 1], most=[2, 3]) == [2, 3]  # what fits nowhere is left out


def test_a_list_in_pieces():
    assert cut([1, 2, 3, 4, 5], 2) == [[1, 2, 3], [4, 5]] and lengths(cut([1, 2], 3)) == [1, 1, 0]


def test_groups_that_have_something_in_common_become_one():
    assert linked([1, 2, 3, 4, 5, 6], [[1, 3], [3, 5], [4]]) == [[1, 3, 5], [2], [4], [6]]
    assert linked([1, 2, 3, 4], [[1, 2], [3, 4], [2, 3]]) == [[1, 2, 3, 4]]
    assert linked([1, 2], []) == [[1], [2]] and linked([], []) == []


def test_short_lists_become_one_with_the_next():
    assert joined([[1, 2], [3], [4], [5, 6]], 3) == [[1, 2], [3, 4], [5, 6]] and joined([[1], [2]], 5) == [[1], [2]] and joined([], 2) == []


def test_who_works_where():
    """Places with a number of things that fit there, and groups that share the things."""
    assert stretches([8, 8, 8], 24, 3) == [(0, 1, 1, 8), (1, 2, 1, 8), (2, 3, 1, 8)]
    assert stretches([5, 10, 8, 12, 6, 9], 37, 4) == [(1, 2, 1, 10), (2, 3, 1, 8), (3, 4, 1, 10), (5, 6, 1, 9)]  # nobody goes to the small ones
    assert stretches([40, 30], 56, 6) == [(0, 1, 3, 28), (1, 2, 3, 28)]  # three groups in each hall
    assert stretches([6, 6, 6, 6], 19, 2) == [(0, 2, 1, 10), (2, 4, 1, 9)]  # two small ones that are next to each other
    assert stretches([8, 8, 3], 19, 2) == [(0, 3, 2, 19)] and stretches([9, 9, 9], 2, 5) == [(0, 1, 1, 1), (1, 2, 1, 1)]
    assert stretches([], 0, 3) == [] == stretches([4], 0, 3)


def test_everybody_works_and_nobody_has_much_more():
    chance = random.Random(3)
    for _ in range(500):
        places = [chance.randint(1, 20) for _ in range(chance.randint(1, 10))]
        many, groups = chance.randint(1, sum(places)), chance.randint(1, 10)
        found = stretches(places, many, groups)
        assert sum(share for *_, share in found) == many and sum(some for _, _, some, _ in found) == min(groups, many)
        assert all(share <= sum(places[first:end]) for first, end, _, share in found)
        assert all(one[1] <= after[0] for one, after in zip(found, found[1:]))
        each = [share / some for _, _, some, share in found]
        assert max(map(ceil, each)) - min(map(int, each)) <= 2


def test_parts_are_whole_lists_where_that_is_possible():
    rooms = [["a"] * 8, ["b"] * 8, ["c"] * 8]
    assert in_parts(rooms, 3) == rooms and lengths(in_parts(rooms, 6)) == [4] * 6
    five = in_parts(rooms, 5)  # one of them goes to two rooms, and nobody has twice as many as the others
    assert lengths(five) == [4, 4, 6, 5, 5] and [len(set(part)) for part in five] == [1, 1, 1, 2, 1]
    assert lengths(in_parts(rooms, 5, apart=4)) == [8, 4, 4, 4, 4]  # unless that is allowed
    two = in_parts(rooms, 2)
    assert lengths(two) == [12, 12] and [len(set(part)) for part in two] == [2, 2]
    assert sorted(sum(two, [])) == sorted(sum(rooms, []))
    assert lengths(in_parts([["a"], ["b"]], 9)) == [1, 1]  # never more parts than things
    assert in_parts([], 3) == [] and in_parts([[], ["a"]], 1) == [["a"]]


def test_the_cheapest_seats():
    assert cheapest([]) == [] and cheapest([[5, 1, 9]]) == [1]
    assert cheapest([[1, 2], [1, 9]]) == [1, 0]  # the first one gives way, because that is cheaper for both together
    chance = random.Random(1)
    for _ in range(200):
        people = chance.randint(1, 5)
        seats = chance.randint(people, 6)
        costs = [[chance.choice([0, 1, 2, 5, 50, 1000]) for _ in range(seats)] for _ in range(people)]
        found = cheapest(costs)
        assert len(set(found)) == people
        best = min(sum(costs[n][seat] for n, seat in enumerate(order)) for order in permutations(range(seats), people))
        assert sum(costs[n][seat] for n, seat in enumerate(found)) == best
