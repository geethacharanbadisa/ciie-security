"""What somebody or an AI wrote as JSON: read generously, and what doesn't work is said in words that help."""

from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from ops.json_files import BIGGEST, FileError, Reader, by_name, given, read

WORDS = {"question": ("name",), "what_it_means": ("description",), "marks": ("max",)}


def why_not(does, *args) -> str:
    with pytest.raises(FileError) as caught:
        does(*args)
    return " ".join(caught.value.problems)


# --- Reading ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    '{"a": [1, 2]}',
    'Here is your file [as you asked]:\n\n```json\n{"a": [1, 2]}\n```\nTell me if you want more {questions}.',
    'Here is your file:\n{"a": [1, 2]}\nGood luck!',
    '{\n  "a": [1, 2,], // the numbers\n}',
    '{"a": /* both\n of them */ [1, 2]}',
    "{“a”: [1, 2]}",
    '\ufeff{"a": [1, 2]}',
])
def test_what_many_get_wrong_is_put_right(text):
    assert read(text) == {"a": [1, 2]}


def test_what_stands_between_quotes_stays_as_it_is():
    text = '{"a": "see https://example.com, ] “quoted” /* no remark */", "b": "two\nlines",}'
    assert read(text) == {"a": "see https://example.com, ] “quoted” /* no remark */", "b": "two\nlines"}


@pytest.mark.parametrize("text, says", [
    ('{\n"a": 1\n"b": 2}', 'Look at line 3: a comma is missing there, or a text has quotes inside it. The line is: "b": 2}'),
    ('{"a": "he said "yes""}', "a text has quotes inside it"),
    ("Look:\n\n{\n  a: 1}", "Look at line 4: a name has to stand between quotes there"),
    ('{"a" 1}', "a colon is missing"),
    ('{"a": Round 1}', "a text has to stand between quotes there"),
    ('{"a": [1, 2', "The file stops before its end."),
    ('{"a": 1} {"a": 2}', "something comes after it"),
    ('{"a": 1, "b": {"c": 1, "c": 2}}', '"c" stands twice in the same part of the file.'),
    ("just words", "a text has to stand between quotes there"),
    ("   ", "There is nothing in it."),
    ("7", "it has to begin with { or [."),
    ("[" * 100_000, "This can't be read."),
])
def test_what_cannot_be_read_is_told_in_plain_words(text, says):
    assert says in why_not(read, text)


# --- From the page -----------------------------------------------------------------------------------------


def sent(content=None, text=""):
    file = None if content is None else SimpleUploadedFile("file.json", content)
    return SimpleNamespace(POST={"text": text}, FILES={"file": file} if file else {})


@pytest.mark.parametrize("content", ["{é}".encode(), "\ufeff{é}".encode(), "{é}".encode("utf-16"), "{é}".encode("cp1252")])
def test_a_file_from_any_program_is_text(content):
    assert given(sent(content)).lstrip("\ufeff") == "{é}"


def test_what_was_pasted_comes_before_a_file():
    assert given(sent(b"{1}", " {2} ")) == "{2}"


@pytest.mark.parametrize("request_, says", [
    (sent(), "Choose the file first, or paste what stands in it."),
    (sent(b"PK\x03\x04..."), "That is an Excel, Word or PDF file."),
    (sent(b"{\0}"), "That file has no text in it."),
    (sent(b" " * (BIGGEST + 1)), "over 1 MB"),
    (sent(text="1" * (BIGGEST + 1)), "over 1 MB"),
])
def test_what_is_no_text_file(request_, says):
    assert says in why_not(given, request_)


# --- Taking it apart ------------------------------------------------------------------------------------------


def test_a_part_goes_by_other_names_too():
    reader = Reader()
    row = {"Name": "Is it new?", "What it means": "", "maxMarks": 5, "how_to": "…", "colour": "red"}
    assert reader.parts(row, WORDS | {"marks": ("max_marks",)}, "") == {"question": "Is it new?", "what_it_means": None, "marks": 5}
    assert not reader.problems and reader.left_out == 'The website doesn\'t know "colour", so what stands there is left out.'


def test_a_list_with_its_names_in_front():
    assert by_name({"Health": [1], "Campus": {"marks": 5}}, WORDS, "name", "holds") == [{"name": "Health", "holds": [1]}, {"name": "Campus", "marks": 5}]
    assert by_name({"question": "Is it new?"}, WORDS, "name", "holds") == {"question": "Is it new?"}  # one part, and no list
    assert by_name({"Health": {"Water": 5}}, WORDS, "name", "holds") == [{"name": "Health", "holds": {"Water": 5}}]  # a list with names in a list


def test_everything_that_is_wrong_is_told_at_once():
    reader = Reader()
    assert reader.number("10 marks", "marks", 0, 100) == 10 and reader.number("25%", "counts", 0, 100, places=0) == 25
    assert reader.yes_or_no("Yes", "") and not reader.yes_or_no(None, "") and reader.texts("one\n\ntwo", "") == ["one", "two"]
    assert reader.text(3, "") == "3" and not reader.problems
    reader.number("ten", "marks", 0, 100), reader.number(1.234, "marks", 0, 5), reader.number(120, "marks", 0, 100)
    reader.yes_or_no("maybe", "anyway"), reader.text(["a"], "about"), reader.text("abc", "tag", 2), reader.texts({"a": 1}, "flags")
    reader.parts("Round 1", WORDS, "rounds"), reader.rows([1, 2, 3], "rounds", 2), reader.twice(["A", "a"], "rounds", "two of them")
    said = why_not(reader.raise_if_wrong)
    for says in ("marks: it should be a number from 0 to 100.", "with at most 2 decimals", "it should be true or false", "a text between quotes",
                 "longer than 2 characters", 'a list of texts, like ["One", "Two"]', "between { and }", "there are 3, and 2 is the most",
                 'two of them have the name "a"'):
        assert says in said
