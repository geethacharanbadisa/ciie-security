"""Who hears how to sign in at an event: the leader of each team, who tells the others, or everyone. Only so many emails can go out in
a day: the leaders of 150 teams all hear within minutes, but 700 people need days."""

from dataclasses import dataclass, field

from registrations.selectors import everyone_at
from teams.selectors import fetch_people, who_speaks_for

LEADERS, EVERYONE = "", "everyone"  # what ?show= says in the address of a page


@dataclass
class WhoHears:
    places: list  # their registrations, by name
    show: str = EVERYONE
    lists: list = field(default_factory=list)  # the two to choose from, for ui/list_tabs.html
    no_team: int = 0  # how many people are in no team, so that no leader tells them

    @property
    def only_leaders(self) -> bool:
        return self.show == LEADERS


def who_hears(event, show) -> WhoHears:
    """The people that a page about signing in is for. As long as there are no teams, that is everyone."""
    everyone = list(everyone_at(event).select_related("team_membership__team__room", "team_membership__team__mentor"))
    leads = set(who_speaks_for(event.teams.all()).values_list("registration", flat=True)) if event.has("teams") else set()
    if not leads:
        return WhoHears(everyone)
    leaders = [place for place in everyone if place.pk in leads]
    lists = [(LEADERS, "The leader of each team", len(leaders)), (EVERYONE, "Everyone", len(everyone))]
    if show == EVERYONE:
        return WhoHears(everyone, EVERYONE, lists)
    fetch_people([place.team for place in leaders])  # the email to a leader names the others
    return WhoHears(leaders, LEADERS, lists, no_team=sum(not place.is_in_a_team for place in everyone))
