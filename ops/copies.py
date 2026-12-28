"""Rows of one event once more for another one, which is set up in the same way."""


def copy_to(event, rows) -> None:
    """Every one of these rows (a query) for this event too, with the same values. What other tables say about them stays where it is."""
    names = [field.attname for field in rows.model._meta.concrete_fields if not field.primary_key and field.name != "event"]
    rows.model.objects.bulk_create(rows.model(event=event, **{name: getattr(row, name) for name in names}) for row in rows)
