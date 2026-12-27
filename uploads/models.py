"""An Excel file on its way into an event, and what its columns were the last time.

A file goes through four steps: upload it, say what each column is, look at what is wrong with the rows, and bring in the rest. What
a sheet can hold is in kinds.py and columns.py, what is wrong with it in checks.py, and each kind of sheet is brought in by a file of
its own: people.py, teams.py, jobs.py, rooms.py and marking.py.
"""

from django.conf import settings
from django.db import models


class ImportUpload(models.Model):
    """A file that somebody uploaded, and what they chose for it so far."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    filename = models.CharField(max_length=255)
    content = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
    mapping = models.JSONField(default=dict, blank=True, help_text="Target field to column index, as last chosen.")
    sheet_name = models.CharField(max_length=100, blank=True, help_text="Empty: the first sheet.")
    constants = models.JSONField(default=dict, blank=True, help_text="Fields not in the sheet, with one value for every row.")
    header_row = models.PositiveIntegerField(default=0, help_text="1-based row holding the column names. 0: the first non-empty row.")
    result = models.JSONField(default=dict, blank=True, help_text="Summary and skipped rows, once imported.")
    imported_at = models.DateTimeField(null=True, blank=True)
    options = models.JSONField(default=dict, blank=True, help_text="Choices on the column step, e.g. how teams are formed.")

    class Meta:
        db_table = "hackathon_importupload"
        verbose_name = "uploaded sheet"

    def __str__(self):
        return self.filename


class ImportMapping(models.Model):
    """What the columns of the last sheet of a kind were at an event, to fill in the next one."""

    event = models.ForeignKey("events.Event", on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20)
    mapping = models.JSONField(default=dict, help_text="Target field to Excel header text.")

    class Meta:
        db_table = "hackathon_importmapping"
        verbose_name = "remembered columns"
        verbose_name_plural = "remembered columns"
        constraints = [models.UniqueConstraint(fields=["event", "kind"], name="import_mapping_unique")]

    def __str__(self):
        return f"{self.kind} at {self.event}"
