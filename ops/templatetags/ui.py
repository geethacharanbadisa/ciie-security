"""Helpers for the shared page parts in templates/ui/."""

from django import forms, template

register = template.Library()


@register.filter
def add_class(field, css):
    """{{ field|add_class:"form-control" }}: the box of a form field with these classes, so that forms say nothing about looks."""
    return field.as_widget(attrs={"class": f"{field.field.widget.attrs.get('class', '')} {css}".strip()})


@register.filter
def in_style(field):
    """{{ field|in_style }}: the box of a form field with the class that its kind of box needs, unless the form gave it one."""
    widget = field.field.widget
    if "class" in widget.attrs:
        return field.as_widget()
    kinds = {forms.CheckboxInput: "form-check-input", forms.Select: "form-select"}
    return field.as_widget(attrs={"class": next((css for kind, css in kinds.items() if isinstance(widget, kind)), "form-control")})


@register.filter
def is_under(path, places):
    """{% if request.path|is_under:"/manage/ /events/new/" %}: whether this page is one of these, or belongs to one."""
    return str(path).startswith(tuple(places.split()))


@register.filter
def is_one_of(name, names):
    """{% if page|is_one_of:"my_events pass" %}"""
    return name in names.split()


@register.filter
def up_to(last):
    """{% for n in 4|up_to %}: 1, 2, 3, 4."""
    return range(1, int(last) + 1)
