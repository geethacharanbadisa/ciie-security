"""Whether the marks of a round can be compared: who is stricter than the others, and which judges have no team in common."""

import pytest
from django.urls import reverse

from access.models import EventJob
from access.services import change_job, give_job
from judging.fairness import compare_judges, groups_apart
from judging.selectors import standings
from tests.marking import give, give_marks, make_round, make_teams
from tests.reading import main_words

pytestmark = pytest.mark.django_db
Job = EventJob.Job


@pytest.fixture
def ideathon(make_event):
    return make_event(kind="ideathon", title="Idea Sprint")


@pytest.fixture
def marked(ideathon, judge_at):
    """marked(round, {"Prof. Asha": {"Rocket": 4}}): these judges gave these teams so many stars, each worth 2 of 10 marks."""
    def mark(round_, stars, submit=True):
        for judge, theirs in stars.items():
            job = ideathon.jobs.judges().filter(person__full_name=judge).first() or judge_at(ideathon, judge)
            for name, given in theirs.items():
                team = ideathon.teams.filter(name=name).first() or make_teams(ideathon, name)[0]
                give_marks(give(job, round_, team)[0], given, submit=submit)
    return mark


def compared(round_) -> list[tuple]:
    """[(judge, how many teams others marked too, how many marks more, "alike" or "far")]"""
    return [(str(one.judge), one.teams, one.more and round(float(one.more), 1), "alike" if one.is_alike else "far" if one.is_far else "")
            for one in compare_judges(round_, standings(round_))]


def test_who_gives_more_than_the_others_for_the_same_teams(ideathon, marked):
    round_ = make_round(ideathon)
    marked(round_, {"Prof. Kind": {"Rocket": 5, "Comet": 4, "Orbit": 5}, "Prof. Fair": {"Rocket": 4, "Comet": 3, "Orbit": 4},
                    "Prof. Strict": {"Rocket": 2, "Comet": 1, "Orbit": 3}})
    assert compared(round_) == [("Prof. Kind", 3, 3.7, "far"), ("Prof. Fair", 3, 0.7, ""), ("Prof. Strict", 3, -4.3, "far")]


def test_a_difference_needs_enough_teams_and_marks_that_are_in(ideathon, marked):
    round_ = make_round(ideathon)
    marked(round_, {"Prof. Asha": {"Rocket": 5, "Comet": 5, "Lotus": 5}, "Prof. Ravi": {"Rocket": 1, "Comet": 1}})
    marked(round_, {"Prof. Zoya": {"Lotus": 1}}, submit=False)
    # Two teams are too few to say, the third one has marks that are not handed in, and Prof. Zoya has none that are.
    assert compared(round_) == [("Prof. Asha", 2, None, ""), ("Prof. Ravi", 2, None, "")]


def apart(round_) -> list[tuple]:
    return [(group.name, group.who, len(group.teams), group.average and float(group.average)) for group in groups_apart(round_, standings(round_))]


def test_groups_that_have_no_team_in_common(ideathon, marked, judge_at):
    round_ = make_round(ideathon)
    marked(round_, {"Prof. Asha": {"Comet": 5, "Lotus": 4}, "Prof. Ravi": {"Comet": 5, "Lotus": 4}, "Prof. Zoya": {"Orbit": 3, "Rocket": 1}})
    make_teams(ideathon, "Nobody's")
    assert apart(round_) == [("Group 1", "Prof. Asha and Prof. Ravi", 2, 9.0), ("Group 2", "Prof. Zoya", 2, 4.0)]
    marked(round_, {"Prof. Zoya": {"Lotus": 3}})  # one team that both have seen connects them
    assert apart(round_) == []


def test_judges_who_all_work_alone(ideathon, marked, judge_at):
    round_ = make_round(ideathon)
    marked(round_, {"Prof. Asha": {"Comet": 5, "Lotus": 4}})
    give(judge_at(ideathon, "Prof. Zoya"), round_, *make_teams(ideathon, "Orbit", "Rocket"))
    assert apart(round_) == [("Prof. Asha", "", 2, 9.0), ("Prof. Zoya", "", 2, None)]
    give(judge_at(ideathon, "Prof. One"), round_, *make_teams(ideathon, "Single"))
    assert apart(round_) == []  # the best one of a single team says nothing


# --- On the pages ----------------------------------------------------------------------------------------


@pytest.fixture
def two_groups(ideathon, marked):
    """A first look of two groups, the first one kinder than the other, and a final after it."""
    first = make_round(ideathon, "First look")
    make_round(ideathon, "Final", opens_at=None, closes_at=None)
    kind, strict = {"Alpha": 5, "Beta": 4, "Gamma": 5}, {"Omega": 2, "Sigma": 3, "Theta": 2}
    marked(first, {"Prof. Asha": kind, "Prof. Ravi": {name: stars - 1 for name, stars in kind.items()}, "Prof. Meena": strict, "Prof. Zoya": strict})
    return first


def test_the_marks_page_says_how_strict_each_judge_is(client, ideathon, two_groups, admin_user):
    client.force_login(admin_user)
    page = f"{reverse('event_marks', args=[ideathon.slug])}?round="
    said = main_words(client.get(f"{page}{two_groups.pk}"))
    assert "How strict is each judge?" in said and "Prof. Asha 3 teams that others marked too 2 more of 10 marks" in said
    assert "Prof. Meena 3 teams that others marked too About the same" in said and "Prof. Ravi 3 teams that others marked too 2 fewer" in said
    assert "Group 1 (Prof. Asha and Prof. Ravi): 8.3 of 10 marks on average" in said and "Group 2 (Prof. Meena and Prof. Zoya): 4.7 of 10" in said
    assert "How strict" not in main_words(client.get(f"{page}{ideathon.rounds.last().pk}"))


def test_the_marks_page_says_nothing_about_judges_with_too_few_teams(client, ideathon, marked, admin_user):
    client.force_login(admin_user)
    round_, page = make_round(ideathon), reverse("event_marks", args=[ideathon.slug])
    marked(round_, {"Prof. Asha": {"Alpha": 5, "Beta": 5}, "Prof. Ravi": {"Alpha": 1, "Beta": 1}})
    said = main_words(client.get(page))
    assert "Alpha" in said and "How strict" not in said
    marked(round_, {"Prof. Asha": {"Gamma": 5}, "Prof. Ravi": {"Gamma": 1}})
    assert "How strict is each judge?" in main_words(client.get(page))
    # Two judges who work alone are in no way compared, and that is worth knowing.
    alone = make_round(ideathon, "Final")
    marked(alone, {"Prof. Asha": {"Alpha": 5, "Beta": 5}, "Prof. Ravi": {"Gamma": 1, "Orbit": 1}})
    said = main_words(client.get(f"{page}?round={alone.pk}"))
    assert "How strict is each judge?" in said and "Every judge marked other teams." in said


def test_as_many_from_each_group_can_go_on(client, ideathon, two_groups, marked, admin_user):
    client.force_login(admin_user)
    page = client.get(reverse("event_who_goes_on", args=[ideathon.slug, two_groups.pk]))
    said, html = main_words(page), page.content.decode()
    assert "The judges worked in 2 groups, and no team was marked by more than one of them." in said and "As many from each group of judges" in said
    assert "Alpha Group 1 9 out of 10" in said and "Sigma Group 2 6 out of 10" in said
    assert html.count('data-group="Group 1"') == html.count('data-group="Group 2"') == 3
    marked(two_groups, {"Prof. Zoya": {"Alpha": 4}})
    assert "from each" not in main_words(client.get(reverse("event_who_goes_on", args=[ideathon.slug, two_groups.pk])))


def test_the_marks_page_of_an_organiser_without_marks_stays_closed(client, ideathon, two_groups, organiser):
    row = give_job(ideathon, organiser, Job.ORGANISER)[0]
    client.force_login(organiser)
    address = f"{reverse('event_marks', args=[ideathon.slug])}?round={two_groups.pk}"
    change_job(row, switches={"see_marks": False})
    assert client.get(address).status_code == 403
    change_job(row, switches={"see_marks": True})
    assert "How strict is each judge?" in main_words(client.get(address))
