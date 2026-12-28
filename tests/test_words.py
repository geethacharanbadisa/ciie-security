from ops.words import counted


def test_one_and_many():
    assert (counted(1, "team"), counted(5, "team"), counted(0, "team")) == ("1 team", "5 teams", "0 teams")
    assert (counted(1, "person", "people"), counted(2, "person", "people")) == ("1 person", "2 people")
