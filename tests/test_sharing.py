"""Sharing things out evenly, with nothing but numbers and lists."""

import random
from itertools import permutations

from judging.sharing import cheapest, cut, in_parts, joined, linked, spread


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


def test_parts_are_whole_lists_where_that_is_possible():
    rooms = [["a"] * 8, ["b"] * 8, ["c"] * 8]
    assert in_parts(rooms, 3) == rooms
    assert lengths(in_parts(rooms, 5)) == [4, 4, 4, 4, 8]  # a piece of a room, but never of two
    assert all(len(set(part)) == 1 for part in in_parts(rooms, 5))
    two = in_parts(rooms, 2)  # each gets one room, and half of the one that is left over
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
