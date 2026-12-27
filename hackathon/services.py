"""The login details that a hackathon hands out to its faculty and, when an admin asks, to its organisers and volunteers."""

from django.db import transaction

from access.models import EventJob
from access.rules import is_admin
from access.selectors import own_password_only
from people.services import issue_temp_password


def issue_credentials(event, expires_at, which="new", *, by):
    """Temporary passwords for this event's judges and mentors and, when an admin asks, its organisers and volunteers.

    Returns [(person, jobs, password)]. People whose password only they may change are left out.
    """
    names = {EventJob.Job.JUDGE: "Faculty", EventJob.Job.MENTOR: "Mentor"}
    if is_admin(by):
        names |= {EventJob.Job.ORGANISER: "Organiser", EventJob.Job.VOLUNTEER: "Volunteer"}
    jobs = list(event.jobs.active().filter(job__in=names).select_related("person"))
    left_out = own_password_only([row.person for row in jobs], by)
    people = {}
    for row in sorted(jobs, key=lambda row: list(names).index(row.job)):
        if row.person_id not in left_out:
            people.setdefault(row.person_id, (row.person, []))[1].append(names[row.job])
    issued = []
    with transaction.atomic():
        for person, roles in sorted(people.values(), key=lambda pr: pr[0].display_name):
            if which == "new" and person.has_usable_password():
                continue
            issued.append((person, ", ".join(roles), issue_temp_password(person, expires_at)))
    return issued
