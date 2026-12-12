import { Fragment, useState } from 'react';

/*
 * One form field described by the API (BACKEND/api/forms_schema.py), drawn
 * exactly like partials/_form_field.html: label, widget, errors, help text.
 * The widget's classes and attributes (form-control, is-invalid, required,
 * placeholder, aria-describedby...) come from the Django form itself.
 */

const ATTRIBUTE_NAMES = {
  class: 'className',
  maxlength: 'maxLength',
  minlength: 'minLength',
  autofocus: 'autoFocus',
  autocomplete: 'autoComplete',
  autocapitalize: 'autoCapitalize',
  spellcheck: 'spellCheck',
  readonly: 'readOnly',
  tabindex: 'tabIndex',
  for: 'htmlFor',
};
const NOT_ATTRIBUTES = new Set(['value', 'checked', 'type']);

/** Django widget attributes as React props. */
export function widgetProps(field) {
  const props = {};
  for (const [name, value] of Object.entries(field.attrs || {})) {
    if (NOT_ATTRIBUTES.has(name)) continue;
    props[ATTRIBUTE_NAMES[name] || name] = value === true && name.startsWith('aria-') ? 'true' : value;
  }
  return props;
}

function Options({ choices }) {
  return choices.map((choice) => (choice.group ? (
    <optgroup key={`g-${choice.group}`} label={choice.group}>
      <Options choices={choice.options} />
    </optgroup>
  ) : (
    <option key={choice.value} value={choice.value}>{choice.label}</option>
  )));
}

/**
 * The widget alone ({{ field }}). `value` is a string (or a boolean for a
 * checkbox); `onChange(name, value)` reports a change.
 */
export function Widget({ field, value, onChange, type }) {
  const props = { ...widgetProps(field), name: field.name, id: field.id || undefined };
  if (field.kind === 'checkbox') {
    return (
      <input type="checkbox" {...props} checked={Boolean(value)}
             onChange={(event) => onChange(field.name, event.target.checked)} />
    );
  }
  if (field.kind === 'select') {
    return (
      <select {...props} value={value ?? ''} onChange={(event) => onChange(field.name, event.target.value)}>
        <Options choices={field.choices} />
      </select>
    );
  }
  if (field.kind === 'textarea') {
    return <textarea {...props} value={value ?? ''} onChange={(event) => onChange(field.name, event.target.value)} />;
  }
  return (
    <input type={type || field.type || 'text'} {...props} value={value ?? ''}
           onChange={(event) => onChange(field.name, event.target.value)} />
  );
}

/** The errors under a field (<div class="invalid-feedback d-block">). */
export function FieldErrors({ field, id }) {
  if (!field.errors.length) return null;
  return (
    <div className="invalid-feedback d-block" id={id}>
      {field.errors.map((error, index) => (
        <Fragment key={index}>
          <i className="bi bi-exclamation-circle" aria-hidden="true"></i> {error}
          {index < field.errors.length - 1 && <br />}
        </Fragment>
      ))}
    </div>
  );
}

/** The show/hide password field (main.js initPasswordToggles). */
function PasswordWidget({ field, value, onChange }) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="password-field">
      <Widget field={field} value={value} onChange={onChange} type={visible ? 'text' : 'password'} />
      <button type="button" className="password-toggle" aria-label={visible ? 'Hide password' : 'Show password'}
              aria-pressed={visible ? 'true' : 'false'} onClick={() => setVisible(!visible)}>
        <i className={visible ? 'bi bi-eye-slash' : 'bi bi-eye'} aria-hidden="true"></i>
      </button>
    </div>
  );
}

export default function FormField({ field, value, onChange, password = false }) {
  return (
    <div className="ed-field">
      <label className="form-label" htmlFor={field.id_for_label || undefined}>
        {field.label}{field.required && <span className="required-mark" aria-hidden="true">*</span>}
      </label>
      {password
        ? <PasswordWidget field={field} value={value} onChange={onChange} />
        : <Widget field={field} value={value} onChange={onChange} />}
      <FieldErrors field={field} id={`${field.id}_error`} />
      {field.help_text && (
        // Help text is HTML written in the Django forms ({{ field.help_text|safe }}).
        <div className="form-text" id={`${field.id}_helptext`} dangerouslySetInnerHTML={{ __html: field.help_text }} />
      )}
    </div>
  );
}

/** Errors for the whole form, as partials/_form_errors.html. */
export function FormErrors({ errors }) {
  if (!errors || !errors.length) return null;
  return (
    <div className="alert alert-danger" role="alert">
      {errors.map((error, index) => (
        <div key={index}><i className="bi bi-exclamation-circle me-1" aria-hidden="true"></i>{error}</div>
      ))}
    </div>
  );
}

/** The current values of a described form, for controlled inputs. */
export function initialValues(form) {
  const values = {};
  for (const [name, field] of Object.entries(form.fields)) {
    values[name] = field.kind === 'checkbox' ? field.checked : field.value;
  }
  return values;
}
