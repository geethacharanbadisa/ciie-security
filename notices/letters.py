"""All the ready-made letters, in the order in which an event comes to them."""

from .after import CertificateReady, HowWasIt, Marks, Winners
from .before import Added, Answers, DayBefore, Ideas, Jobs, NoTeam, Times

LETTERS = {letter.key: letter for letter in (Added, Jobs, Answers, NoTeam, Ideas, Times, DayBefore, Marks, Winners, HowWasIt, CertificateReady)}
BY_THEMSELVES = [letter for letter in LETTERS.values() if letter.rule]
