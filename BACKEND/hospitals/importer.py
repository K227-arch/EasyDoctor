"""
Import hospitals from a CSV file.

There is no official CSV format for Ugandan facilities, so EasyDoctor
defines its own: the columns in COLUMNS, one hospital per row, with a header
row (download the template from the administrator dashboard).

Rules:
- every row is checked with the Hospital model's own validation (required
  fields, facility type choices, phone, email, website, coordinates,
  registration number format) before anything is saved;
- a row that matches an existing hospital, by registration number or by name
  within the same district (the model's own unique rules), or an earlier row
  of the same file, is SKIPPED: existing records are never changed;
- imported hospitals are always Pending, whatever the file says; an
  administrator approves them one by one, and no affiliations are created;
- registration numbers are taken from the file only, never made up;
- the template's example row (EXAMPLE_ROW) is rejected if it is uploaded
  unchanged, so a made-up hospital is never saved;
- valid rows are saved one at a time, each in its own savepoint, inside one
  transaction: a row the database refuses is reported and the rest carry on,
  and an unexpected error rolls the whole import back.

analyse_csv() never writes to the database (used for the preview);
import_csv() analyses the file again and saves the valid rows, and returns
the rejected rows as a CSV file (failed_rows_csv) to correct and upload again.
"""

import csv
import io
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.forms import normalize_phone_number
from professionals.validators import normalize_registration_number

from .models import ApprovalStatus, Hospital

# The template's columns, in order. Header names are matched without regard
# to case, surrounding spaces, or spaces/hyphens instead of underscores.
COLUMNS = (
    'name', 'facility_type', 'registration_number', 'district', 'address',
    'phone_number', 'email', 'website', 'latitude', 'longitude', 'description',
)
REQUIRED_COLUMNS = ('name', 'facility_type', 'district', 'address', 'phone_number', 'email')

COLUMN_LABELS = {
    'name': 'Hospital name',
    'facility_type': 'Facility type',
    'registration_number': 'Registration number',
    'district': 'District',
    'address': 'Physical address',
    'phone_number': 'Phone number',
    'email': 'Email address',
    'website': 'Website',
    'latitude': 'Latitude',
    'longitude': 'Longitude',
    'description': 'Description',
}

# The template's example row: one value per column, in the format the importer
# accepts, and clearly fictional (example.com addresses, an "EXAMPLE-" number).
# A row that still carries its name or registration number is rejected, so an
# unedited template never saves a made-up hospital.
EXAMPLE_ROW = {
    'name': 'EXAMPLE Health Centre (replace this row)',
    'facility_type': 'health_centre_iii',
    'registration_number': 'EXAMPLE-0001',
    'district': 'Kampala',
    'address': 'Plot 1, Example Road, Kampala',
    'phone_number': '+256700000000',
    'email': 'info@example.com',
    'website': 'https://www.example.com',
    'latitude': '0.347596',
    'longitude': '32.582520',
    'description': 'Example only. Describe the services the facility offers.',
}
EXAMPLE_ROW_ERROR = (
    'This is the example row from the template. Replace it with a real '
    'hospital, or delete it.'
)

# Added after the hospital columns in the failed-rows file. They are ignored
# when that file is uploaded again, so it can be corrected and re-imported as is.
FAILED_EXTRA_COLUMNS = ('csv_row', 'errors')

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000

VALID, DUPLICATE, INVALID = 'valid', 'duplicate', 'invalid'


class CSVFileError(Exception):
    """The file as a whole cannot be read (not the problems of single rows)."""


def template_csv():
    """
    The CSV template: the header row (exactly COLUMNS) and one example row
    showing the format of each field. The example is fictional, and the
    importer rejects it if it is uploaded unchanged (_is_example_row).
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    writer.writerow([EXAMPLE_ROW[column] for column in COLUMNS])
    return buffer.getvalue()


def _is_example_row(values):
    """True if the row still has the template example's name or registration number."""
    name = ' '.join((values.get('name') or '').split()).lower()
    number = normalize_registration_number(values.get('registration_number') or '')
    return name == EXAMPLE_ROW['name'].lower() or number == EXAMPLE_ROW['registration_number']


def failed_rows_csv(rows):
    """
    The rejected (invalid) rows as CSV, exactly as they were in the file, with
    their original row number and the reasons they were rejected. None if no
    row was rejected. Skipped duplicates are not included: there is nothing
    to correct in them.
    """
    failed = [row for row in rows if row['status'] == INVALID]
    if not failed:
        return None
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS + FAILED_EXTRA_COLUMNS)
    for row in failed:
        writer.writerow(
            [row['values'].get(column, '') for column in COLUMNS]
            + [row['row'], ' | '.join(row['errors'])]
        )
    return buffer.getvalue()


def facility_type_choices():
    return [{'value': value, 'label': str(label)} for value, label in Hospital.FacilityType.choices]


def _key(text):
    return ' '.join((text or '').replace('-', ' ').replace('_', ' ').split()).lower()


# Facility type by its value ("general_hospital") or its label ("General Hospital").
_FACILITY_TYPES = {}
for _value, _label in Hospital.FacilityType.choices:
    _FACILITY_TYPES[_key(_value)] = _value
    _FACILITY_TYPES[_key(str(_label))] = _value


def _read_rows(uploaded):
    """Decode the upload and return (header mapping, ignored columns, rows as (line, dict))."""
    name = getattr(uploaded, 'name', '') or ''
    if not name.lower().endswith('.csv'):
        raise CSVFileError('Choose a .csv file.')
    if uploaded.size > MAX_FILE_BYTES:
        raise CSVFileError(f'The file is too large. The limit is {MAX_FILE_BYTES // (1024 * 1024)} MB.')
    raw = uploaded.read()
    if hasattr(uploaded, 'seek'):
        uploaded.seek(0)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise CSVFileError('The file could not be read as UTF-8 text. Save it as "CSV UTF-8" and try again.')
    if '\x00' in text:
        raise CSVFileError('The file does not look like a CSV text file.')

    reader = csv.reader(io.StringIO(text, newline=''))
    try:
        header = next(reader)
    except StopIteration:
        raise CSVFileError('The file is empty.')
    except csv.Error as error:
        raise CSVFileError(f'The header row could not be read: {error}.')

    columns = {}  # column name -> index in the row
    ignored = []
    for index, heading in enumerate(header):
        key = _key(heading).replace(' ', '_')
        if key in COLUMNS and key not in columns:
            columns[key] = index
        elif heading.strip():
            ignored.append(heading.strip())
    missing = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing:
        raise CSVFileError(
            'The header row is missing these required columns: '
            + ', '.join(missing) + '. Use the CSV template.'
        )

    rows = []
    try:
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # blank line
            if len(rows) >= MAX_ROWS:
                raise CSVFileError(f'The file has more than {MAX_ROWS} rows. Split it into smaller files.')
            values = {
                column: (cells[index].strip() if index < len(cells) else '')
                for column, index in columns.items()
            }
            rows.append((reader.line_num, values))
    except csv.Error as error:
        raise CSVFileError(f'Line {reader.line_num} could not be read: {error}.')
    if not rows:
        raise CSVFileError('The file has a header row but no hospitals.')
    return ignored, rows


def _hospital_from(values):
    """An unsaved Pending Hospital from one row, plus the errors found while converting values."""
    errors = {}
    data = {column: values.get(column, '') for column in COLUMNS}

    facility = data['facility_type']
    if facility:
        matched = _FACILITY_TYPES.get(_key(facility))
        if matched is None:
            errors['facility_type'] = [
                f'"{facility}" is not a supported facility type. Use one of: '
                + ', '.join(str(label) for _, label in Hospital.FacilityType.choices) + '.'
            ]
        data['facility_type'] = matched or ''

    data['phone_number'] = normalize_phone_number(data['phone_number']) if data['phone_number'] else ''

    for column in ('latitude', 'longitude'):
        text = data[column]
        if not text:
            data[column] = None
            continue
        try:
            data[column] = Decimal(text)
            if not data[column].is_finite():
                raise InvalidOperation
        except InvalidOperation:
            errors[column] = [f'"{text}" is not a number.']
            data[column] = None

    hospital = Hospital(**data, status=ApprovalStatus.PENDING)
    return hospital, errors


def _messages(error_dict):
    out = []
    for field, messages in error_dict.items():
        label = COLUMN_LABELS.get(field)
        for message in messages:
            out.append(f'{label}: {message}' if label else message)
    return out


class _Seen:
    """Hospitals already in the database or earlier in the file, for duplicate checks."""

    def __init__(self):
        self.by_registration = {}  # number -> description
        self.by_name = {}          # (name, district) lowercased -> description

    def add(self, hospital, description):
        if hospital.registration_number:
            self.by_registration.setdefault(hospital.registration_number, description)
        self.by_name.setdefault((hospital.name.lower(), hospital.district.lower()), description)

    def match(self, hospital):
        if hospital.registration_number and hospital.registration_number in self.by_registration:
            return 'registration number', self.by_registration[hospital.registration_number]
        found = self.by_name.get((hospital.name.lower(), hospital.district.lower()))
        if found:
            return 'name and district', found
        return None


def _existing_match(hospital):
    """An existing hospital with the same registration number, or the same name in the same district."""
    if hospital.registration_number:
        existing = Hospital.objects.filter(registration_number=hospital.registration_number).first()
        if existing:
            return 'registration number', existing
    if hospital.name and hospital.district:
        existing = Hospital.objects.filter(
            name__iexact=hospital.name, district__iexact=hospital.district,
        ).first()
        if existing:
            return 'name and district', existing
    return None


def _analyse_rows(rows):
    """Classify every row as valid, duplicate (skipped) or invalid (rejected)."""
    results = []
    seen_in_file = _Seen()
    for line, values in rows:
        hospital, errors = _hospital_from(values)
        # Normalise as the model does (name spacing, registration number case),
        # so duplicates are compared the way the database compares them.
        hospital.name = ' '.join(hospital.name.split())
        hospital.district = hospital.district.strip()
        hospital.registration_number = normalize_registration_number(hospital.registration_number)

        row = {'row': line, 'values': values, 'status': VALID, 'errors': [], 'duplicate_of': None}

        if _is_example_row(values):
            row.update(status=INVALID, errors=[EXAMPLE_ROW_ERROR], field_errors={'name': [EXAMPLE_ROW_ERROR]})
        elif (match := _existing_match(hospital)):
            by, existing = match
            row.update(status=DUPLICATE, duplicate_of={'id': existing.pk, 'name': existing.name, 'by': by})
            row['errors'] = [
                f'Already registered as "{existing.name}" ({existing.district}), same {by}. '
                'Skipped; the existing record was not changed.'
            ]
        elif (in_file := seen_in_file.match(hospital)):
            by, earlier = in_file
            row.update(status=DUPLICATE, duplicate_of={'row': earlier, 'by': by})
            row['errors'] = [f'Same {by} as row {earlier} of this file. Skipped.']
        else:
            try:
                # The model's own checks: required fields, choices, formats,
                # coordinates, and its unique and check constraints.
                hospital.full_clean()
            except ValidationError as error:
                for field, messages in error.message_dict.items():
                    errors.setdefault(field, [])
                    errors[field].extend(m for m in messages if m not in errors[field])
            if errors:
                row.update(status=INVALID, errors=_messages(errors), field_errors=errors)

        if row['status'] == VALID:
            # Only rows that will be imported count: a later copy of a
            # rejected row is judged on its own.
            seen_in_file.add(hospital, line)
        row['_hospital'] = hospital if row['status'] == VALID else None
        results.append(row)
    return results


def _public(row):
    return {key: value for key, value in row.items() if not key.startswith('_')}


def _summary(rows, ignored_columns):
    counts = {VALID: 0, DUPLICATE: 0, INVALID: 0}
    for row in rows:
        counts[row['status']] += 1
    return {
        'columns': list(COLUMNS),
        'ignored_columns': ignored_columns,
        'total': len(rows),
        'valid': counts[VALID],
        'duplicates': counts[DUPLICATE],
        'invalid': counts[INVALID],
        'rows': [_public(row) for row in rows],
    }


def analyse_csv(uploaded):
    """Preview: what importing this file would do. Never writes to the database."""
    ignored, rows = _read_rows(uploaded)
    return _summary(_analyse_rows(rows), ignored)


def import_csv(uploaded, on_created=None):
    """
    Save the valid rows as Pending hospitals. Returns the analysis with
    `imported`, `skipped` (duplicates) and `rejected` (invalid) counts, and
    the id of each hospital created. `on_created(hospital)` runs for each
    one inside the same savepoint (e.g. to write the audit log).
    """
    ignored, raw_rows = _read_rows(uploaded)
    with transaction.atomic():
        rows = _analyse_rows(raw_rows)
        for row in rows:
            hospital = row.get('_hospital')
            if hospital is None:
                continue
            hospital.status = ApprovalStatus.PENDING  # never approved by an import
            try:
                with transaction.atomic():
                    hospital.save()
                    if on_created:
                        on_created(hospital)
            except ValidationError as error:
                # e.g. created by someone else since the analysis
                messages = _messages(error.message_dict) if hasattr(error, 'error_dict') else error.messages
                row.update(status=INVALID, errors=messages)
            except IntegrityError:
                row.update(status=DUPLICATE, errors=['A matching hospital was saved at the same time. Skipped.'])
            else:
                row['hospital_id'] = hospital.pk
    result = _summary(rows, ignored)
    result.update(
        imported=sum(1 for r in rows if r.get('hospital_id')),
        skipped=result['duplicates'],
        rejected=result['invalid'],
        failed_csv=failed_rows_csv(rows),
    )
    return result
