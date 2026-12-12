"""
Tests for hospitals.importer (CSV import). Every file is built in memory and
every record lives only in the temporary test database.
"""

import csv
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from . import importer
from .models import ApprovalStatus, Hospital

HEADER = 'name,facility_type,registration_number,district,address,phone_number,email,website,latitude,longitude\n'


def csv_file(body, header=HEADER, name='hospitals.csv', encoding='utf-8'):
    return SimpleUploadedFile(name, (header + body).encode(encoding), content_type='text/csv')


def existing(name='Mengo Hospital', district='Kampala', registration_number='', **extra):
    return Hospital.objects.create(
        name=name, district=district, registration_number=registration_number,
        facility_type=Hospital.FacilityType.GENERAL_HOSPITAL, email='info@mengo.example',
        phone_number='+256414000001', address='Mengo Hill', status=ApprovalStatus.APPROVED, **extra,
    )


GOOD = 'Kira Health Centre,health_centre_iv,HC/2024/17,Wakiso,Kira Road,0414 123 456,info@kira.example,https://kira.example,0.3976,32.6390\n'


class TemplateTests(TestCase):
    def template_rows(self):
        return list(csv.reader(io.StringIO(importer.template_csv())))

    def test_template_has_the_exact_header_and_one_example_row(self):
        rows = self.template_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(tuple(rows[0]), importer.COLUMNS)
        self.assertEqual(dict(zip(rows[0], rows[1])), importer.EXAMPLE_ROW)

    def test_example_row_fills_every_column_in_the_accepted_format(self):
        example = importer.EXAMPLE_ROW
        self.assertEqual(set(example), set(importer.COLUMNS))
        self.assertTrue(all(example.values()))
        self.assertIn(example['facility_type'], Hospital.FacilityType.values)
        # Fictional: reserved example.com addresses and an EXAMPLE- number.
        self.assertTrue(example['email'].endswith('@example.com'))
        self.assertIn('example.com', example['website'])
        self.assertTrue(example['registration_number'].startswith('EXAMPLE'))
        # The model's own validation accepts every value.
        hospital, errors = importer._hospital_from(example)
        self.assertEqual(errors, {})
        hospital.full_clean()

    def test_unchanged_template_saves_nothing(self):
        upload = csv_file('', header=importer.template_csv())
        analysis = importer.analyse_csv(upload)
        self.assertEqual(analysis['invalid'], 1)
        self.assertEqual(analysis['rows'][0]['errors'], [importer.EXAMPLE_ROW_ERROR])
        result = importer.import_csv(csv_file('', header=importer.template_csv()))
        self.assertEqual(result['imported'], 0)
        self.assertFalse(Hospital.objects.exists())

    def test_a_row_keeping_the_example_name_or_number_is_rejected(self):
        header = ','.join(importer.COLUMNS) + '\n'
        body = (
            'EXAMPLE Health Centre (replace this row),clinic,,Gulu,Main Street,+256712345678,a@b.org,,,,\n'
            'Gulu Community Clinic,clinic,example-0001,Gulu,Main Street,+256712345679,c@d.org,,,,\n'
        )
        analysis = importer.analyse_csv(csv_file(body, header=header))
        self.assertEqual([r['errors'] for r in analysis['rows']], [[importer.EXAMPLE_ROW_ERROR]] * 2)

    def test_template_with_the_example_replaced_imports_as_pending(self):
        rows = self.template_rows()
        rows[1] = [{
            'name': 'Gulu Community Clinic', 'facility_type': 'Clinic', 'registration_number': '',
            'district': 'Gulu', 'address': 'Main Street, Gulu', 'phone_number': '0712 345 678',
            'email': 'clinic@example.org', 'website': '', 'latitude': '2.7724', 'longitude': '32.2881',
            'description': '',
        }[column] for column in rows[0]]
        buffer = io.StringIO()
        csv.writer(buffer).writerows(rows)
        result = importer.import_csv(csv_file('', header=buffer.getvalue()))
        self.assertEqual(result['imported'], 1)
        hospital = Hospital.objects.get()
        self.assertEqual(hospital.status, ApprovalStatus.PENDING)
        self.assertEqual(hospital.phone_number, '+256712345678')


class AnalyseTests(TestCase):
    def analyse(self, body, **kwargs):
        return importer.analyse_csv(csv_file(body, **kwargs))

    def test_valid_row_is_ready_and_nothing_is_saved(self):
        result = self.analyse(GOOD)
        self.assertEqual((result['total'], result['valid'], result['duplicates'], result['invalid']), (1, 1, 0, 0))
        self.assertEqual(result['rows'][0]['row'], 2)  # line 2 of the file (line 1 is the header)
        self.assertFalse(Hospital.objects.exists())

    def test_facility_type_by_value_or_name(self):
        result = self.analyse(
            'A Clinic,Clinic,,Gulu,Main Street,+256414000002,a@clinic.example,,,\n'
            'B Centre,health-centre-iii,,Gulu,Main Street,+256414000003,b@clinic.example,,,\n'
        )
        self.assertEqual(result['valid'], 2)

    def test_unsupported_facility_type_is_reported(self):
        result = self.analyse('X Hospital,mega_hospital,,Gulu,Road,+256414000002,x@h.example,,,\n')
        row = result['rows'][0]
        self.assertEqual(row['status'], importer.INVALID)
        self.assertTrue(any('"mega_hospital" is not a supported facility type' in e for e in row['errors']))

    def test_missing_and_invalid_values_are_reported_per_row(self):
        result = self.analyse(
            ',clinic,,Gulu,Road,+256414000002,a@h.example,,,\n'          # no name
            'B Clinic,clinic,,Gulu,Road,12,not-an-email,,,\n'             # bad phone and email
            'C Clinic,clinic,,Gulu,Road,+256414000004,c@h.example,,abc,32\n'  # bad latitude
            'D Clinic,clinic,,Gulu,Road,+256414000005,d@h.example,,1.5,\n'    # only one coordinate
            'E Clinic,clinic,??,Gulu,Road,+256414000006,e@h.example,,,\n'     # bad registration number
            'F Clinic,clinic,,Gulu,Road,+256414000007,f@h.example,,95,30\n'   # latitude out of range
        )
        self.assertEqual(result['invalid'], 6)
        errors = {row['row']: ' '.join(row['errors']) for row in result['rows']}
        self.assertIn('Hospital name', errors[2])
        self.assertIn('Phone number', errors[3])
        self.assertIn('Email address', errors[3])
        self.assertIn('"abc" is not a number', errors[4])
        self.assertIn('both latitude and longitude', errors[5])
        self.assertIn('Registration number', errors[6])
        self.assertIn('Latitude', errors[7])
        self.assertFalse(Hospital.objects.exists())

    def test_duplicates_of_existing_hospitals_are_skipped(self):
        existing(registration_number='HC/2024/17', name='Kira HC IV', district='Wakiso')
        existing(name='Mengo Hospital', district='Kampala')
        result = self.analyse(
            GOOD  # same registration number as an existing hospital, different name
            + 'MENGO  hospital,general_hospital,,kampala,Hill,+256414000009,m@h.example,,,\n'  # same name+district
            + 'Mengo Hospital,general_hospital,,Mukono,Hill,+256414000010,m2@h.example,,,\n'  # other district: fine
        )
        statuses = [row['status'] for row in result['rows']]
        self.assertEqual(statuses, [importer.DUPLICATE, importer.DUPLICATE, importer.VALID])
        self.assertEqual(result['rows'][0]['duplicate_of']['by'], 'registration number')
        self.assertEqual(result['rows'][1]['duplicate_of']['by'], 'name and district')

    def test_registration_numbers_compare_as_the_model_stores_them(self):
        existing(registration_number='HC/2024/17')
        result = self.analyse(GOOD.replace('HC/2024/17', ' hc/2024/17 '))
        self.assertEqual(result['rows'][0]['status'], importer.DUPLICATE)

    def test_duplicates_within_the_file_are_skipped(self):
        result = self.analyse(GOOD + GOOD.replace('Kira Health Centre', 'Kira HC'))
        self.assertEqual([r['status'] for r in result['rows']], [importer.VALID, importer.DUPLICATE])
        self.assertIn('row 2', result['rows'][1]['errors'][0])

    def test_a_copy_of_a_rejected_row_is_judged_on_its_own(self):
        bad = GOOD.replace('info@kira.example', 'bad-email')
        result = self.analyse(bad + GOOD)
        self.assertEqual([r['status'] for r in result['rows']], [importer.INVALID, importer.VALID])

    def test_status_column_is_ignored(self):
        result = self.analyse(GOOD.rstrip('\n') + ',approved\n', header=HEADER.rstrip('\n') + ',status\n')
        self.assertEqual(result['ignored_columns'], ['status'])
        self.assertEqual(result['valid'], 1)

    def test_headers_are_matched_loosely_and_blank_lines_skipped(self):
        header = 'Name, Facility Type ,registration-number,DISTRICT,address,phone_number,email\n'
        result = self.analyse('\nA Clinic,clinic,,Gulu,Road,+256414000002,a@h.example\n\n', header=header)
        self.assertEqual((result['total'], result['valid']), (1, 1))


class FileProblemTests(TestCase):
    def assertFileError(self, uploaded, text):
        with self.assertRaises(importer.CSVFileError) as caught:
            importer.analyse_csv(uploaded)
        self.assertIn(text, str(caught.exception))

    def test_unusable_files_are_refused_as_a_whole(self):
        self.assertFileError(csv_file(GOOD, name='hospitals.xlsx'), 'Choose a .csv file')
        self.assertFileError(csv_file('', header=''), 'The file is empty')
        self.assertFileError(csv_file(''), 'no hospitals')
        self.assertFileError(csv_file(GOOD, header='name,district\n'), 'missing these required columns')
        self.assertFileError(
            SimpleUploadedFile('h.csv', b'\xff\xfe\x00n\x00a', content_type='text/csv'), 'UTF-8',
        )
        self.assertFalse(Hospital.objects.exists())

    def test_too_many_rows(self):
        body = ''.join(
            f'Clinic {n},clinic,,Gulu,Road,+256414{n:06d},c{n}@h.example,,,\n' for n in range(importer.MAX_ROWS + 1)
        )
        self.assertFileError(csv_file(body), 'more than')

    def test_excel_utf8_bom_is_accepted(self):
        result = importer.analyse_csv(csv_file(GOOD, encoding='utf-8-sig'))
        self.assertEqual(result['valid'], 1)


class ImportTests(TestCase):
    def test_valid_rows_are_saved_as_pending_and_the_rest_reported(self):
        existing(name='Mengo Hospital', district='Kampala')
        logged = []
        result = importer.import_csv(csv_file(
            GOOD
            + 'Mengo Hospital,general_hospital,,Kampala,Hill,+256414000009,m@h.example,,,\n'
            + 'Bad Clinic,clinic,,Gulu,Road,12,bad,,,\n'
        ), on_created=logged.append)
        self.assertEqual((result['imported'], result['skipped'], result['rejected']), (1, 1, 1))
        hospital = Hospital.objects.get(name='Kira Health Centre')
        self.assertEqual(hospital.status, ApprovalStatus.PENDING)
        self.assertEqual((hospital.registration_number, hospital.phone_number, str(hospital.latitude)),
                         ('HC/2024/17', '+256414123456', '0.397600'))
        self.assertEqual(result['rows'][0]['hospital_id'], hospital.pk)
        self.assertEqual(logged, [hospital])
        self.assertEqual(Hospital.objects.count(), 2)

    def test_existing_hospitals_are_never_changed(self):
        original = existing(registration_number='HC/2024/17', name='Kira HC IV', district='Wakiso')
        before = Hospital.objects.filter(pk=original.pk).values().get()
        importer.import_csv(csv_file(GOOD))
        self.assertEqual(Hospital.objects.filter(pk=original.pk).values().get(), before)
        self.assertEqual(Hospital.objects.count(), 1)

    def test_imported_hospitals_are_never_approved(self):
        importer.import_csv(csv_file(
            GOOD.rstrip('\n') + ',approved\n', header=HEADER.rstrip('\n') + ',status\n',
        ))
        self.assertEqual(Hospital.objects.get().status, ApprovalStatus.PENDING)

    def test_importing_twice_creates_no_duplicates(self):
        importer.import_csv(csv_file(GOOD))
        second = importer.import_csv(csv_file(GOOD))
        self.assertEqual((second['imported'], second['skipped']), (0, 1))
        self.assertEqual(Hospital.objects.count(), 1)

    def test_an_unexpected_error_rolls_the_whole_import_back(self):
        def fail_on_second(hospital, calls=[]):
            calls.append(hospital)
            if len(calls) == 2:
                raise RuntimeError('boom')

        with self.assertRaises(RuntimeError):
            importer.import_csv(
                csv_file(GOOD + GOOD.replace('Kira Health Centre', 'Other').replace('HC/2024/17', 'HC/2024/18')),
                on_created=fail_on_second,
            )
        self.assertFalse(Hospital.objects.exists())


class DescriptionColumnTests(TestCase):
    def test_description_is_optional_and_imported(self):
        header = HEADER.rstrip('\n') + ',description\n'
        result = importer.import_csv(csv_file(GOOD.rstrip('\n') + ',"Maternity, theatre and lab"\n', header=header))
        self.assertEqual(result['imported'], 1)
        self.assertEqual(Hospital.objects.get().description, 'Maternity, theatre and lab')
        # Files without the column still work (it is optional).
        self.assertEqual(importer.analyse_csv(csv_file(
            GOOD.replace('Kira Health Centre', 'Other HC').replace('HC/2024/17', 'HC/2024/18')))['valid'], 1)

    def test_too_long_description_is_rejected(self):
        header = HEADER.rstrip('\n') + ',description\n'
        result = importer.analyse_csv(csv_file(GOOD.rstrip('\n') + ',' + 'x' * 2001 + '\n', header=header))
        self.assertEqual(result['invalid'], 1)
        self.assertTrue(any(e.startswith('Description:') for e in result['rows'][0]['errors']))


class FailedRowsCsvTests(TestCase):
    MIXED = (
        GOOD
        + 'No Email Clinic,clinic,,Gulu,Road,+256414000002,,,,\n'          # missing required field
        + 'Far Away,clinic,,Gulu,Road,+256414000003,f@a.example,,123,32\n'  # latitude out of range
        + 'Copy,clinic,HC/2024/17,Gulu,Road,+256414000004,c@a.example,,,\n'  # same registration number as row 2
    )

    def test_mixed_rows_import_the_valid_ones_and_list_only_rejected_rows(self):
        import csv
        import io

        result = importer.import_csv(csv_file(self.MIXED))
        self.assertEqual((result['total'], result['imported'], result['skipped'], result['rejected']), (4, 1, 1, 2))
        self.assertEqual(Hospital.objects.get().status, ApprovalStatus.PENDING)
        rows = list(csv.DictReader(io.StringIO(result['failed_csv'])))
        self.assertEqual([r['csv_row'] for r in rows], ['3', '4'])
        self.assertEqual(list(rows[0])[:len(importer.COLUMNS)], list(importer.COLUMNS))
        self.assertIn('Email address', rows[0]['errors'])
        self.assertIn('Latitude', rows[1]['errors'])
        self.assertEqual(rows[1]['latitude'], '123')  # values exactly as uploaded

    def test_failed_rows_file_can_be_corrected_and_uploaded_again(self):
        failed = importer.import_csv(csv_file(self.MIXED))['failed_csv']
        corrected = failed.replace(',,,,,,3,', ',e@n.example,,,,,3,', 1).replace(',123,', ',0.5,', 1)
        again = importer.analyse_csv(csv_file(corrected, header=''))
        self.assertEqual(again['ignored_columns'], list(importer.FAILED_EXTRA_COLUMNS))
        self.assertEqual(again['valid'], 2, again['rows'])

    def test_no_file_when_nothing_failed(self):
        self.assertIsNone(importer.import_csv(csv_file(GOOD))['failed_csv'])
