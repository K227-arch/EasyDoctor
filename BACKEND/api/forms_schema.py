"""
Describe a Django form as JSON, so the React pages can render exactly what
the templates render (partials/_form_field.html) without repeating any form
logic: labels, choices, placeholders, help text, the Bootstrap classes from
StyledFormMixin, `required`, `is-invalid`, aria attributes and the errors all
come from the same Django form the old pages use. Validation stays in Django.
"""

from django import forms


def _option(option):
    return {
        'value': '' if option['value'] is None else str(option['value']),
        'label': str(option['label']),
    }


def field_schema(bound_field):
    """One bound field, described the way BoundField.as_widget() would render it."""
    field = bound_field.field
    widget = field.widget
    attrs = bound_field.build_widget_attrs({}, widget)
    if bound_field.auto_id and 'id' not in widget.attrs:
        attrs.setdefault('id', bound_field.auto_id)
    context = widget.get_context(bound_field.html_name, bound_field.value(), attrs)['widget']

    if isinstance(widget, forms.CheckboxInput):
        kind = 'checkbox'
    elif isinstance(widget, forms.Select):
        kind = 'select'
    elif isinstance(widget, forms.Textarea):
        kind = 'textarea'
    else:
        kind = 'input'

    widget_attrs = {
        key: value for key, value in context['attrs'].items()
        if value is not None and value is not False
    }
    schema = {
        'name': bound_field.html_name,
        'id': bound_field.auto_id or None,
        'id_for_label': bound_field.id_for_label or None,
        'label': str(bound_field.label),
        'required': field.required,
        'kind': kind,
        'type': context.get('type'),
        'attrs': widget_attrs,
        'help_text': str(field.help_text or ''),
        'errors': [str(error) for error in bound_field.errors],
    }
    if kind == 'checkbox':
        schema['checked'] = bool(context['attrs'].get('checked'))
    elif kind == 'select':
        selected = [str(v) for v in context['value']]
        schema['value'] = selected[0] if selected else ''
        groups = []
        for group_name, options, _index in context['optgroups']:
            if group_name:
                groups.append({'group': str(group_name), 'options': [_option(o) for o in options]})
            else:
                groups.extend(_option(o) for o in options)
        schema['choices'] = groups
    else:
        value = context.get('value')
        schema['value'] = '' if value is None else str(value)
    return schema


def form_schema(form):
    """Every field of a form in order, plus the errors that belong to the whole form."""
    return {
        'fields': {bf.name: field_schema(bf) for bf in form},
        'non_field_errors': [str(error) for error in form.non_field_errors()],
    }
