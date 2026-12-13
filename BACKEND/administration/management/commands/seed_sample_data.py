"""
Fill a development database with realistic sample data: an administrator,
patients, professionals (verified, pending and rejected), hospitals and
affiliations, availability slots, appointments in every status, and the
notifications those appointments produce.

Records go through the same models and service functions as the real app,
so every validation rule applies. The only exception is "completed" visits:
a visit can only be completed after it has happened, and slots cannot be
created in the past, so those appointments are booked in the future and then
moved back in time with a direct update.

For local development only. All sample accounts use the domain
@easydoctor.test and the password printed at the end.
"""

from datetime import date, time, timedelta

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from appointments import services as appointment_services
from appointments.models import Appointment, AppointmentStatus
from availability.models import AvailabilitySlot, kampala_now
from hospitals.models import Hospital, HospitalAffiliation
from notifications import events as notify
from patients.models import PatientProfile
from professionals.models import ProfessionalProfile
from services.models import HomeCareService, ProfessionalService
from verification.models import OFFICIAL_PORTAL_URL, VerificationStatus
from verification.services import request_verification

PASSWORD = 'EasyDoctor@2026'
ADMIN_EMAIL = 'admin@easydoctor.test'

Title = ProfessionalProfile.ProfessionalTitle
Council = ProfessionalProfile.ProfessionalCouncil
Practice = ProfessionalProfile.PracticeType

# (first, last, title, council, reg no, qualification, years, district,
#  practice, verification outcome, service names, bio)
PROFESSIONALS = [
    ('Sarah', 'Namugga', Title.DOCTOR, Council.UMDPC, 'UMDPC/23451',
     'MBChB, MMed Internal Medicine', 12, 'Kampala', Practice.HOSPITAL_AFFILIATED, 'verified',
     ['General medical assessments', 'Patient consultations', 'Minor illness assessments',
      'Medical follow-up visits', 'Routine health checkups'],
     'Physician with over ten years of experience caring for adults with chronic conditions.'),
    ('Joseph', 'Okello', Title.DOCTOR, Council.UMDPC, 'UMDPC/18734',
     'MBChB', 8, 'Wakiso', Practice.HOSPITAL_AFFILIATED, 'verified',
     ['General medical assessments', 'Patient consultations', 'Diabetes monitoring',
      'Hypertension follow-up', 'Recovery assessments after hospital discharge'],
     'Medical officer offering home visits around Wakiso and Entebbe.'),
    ('Grace', 'Atim', Title.NURSE, Council.UNMC, 'UNMC/RN/45120',
     'Diploma in Nursing', 6, 'Kampala', Practice.HOSPITAL_AFFILIATED, 'verified',
     ['Wound cleaning', 'Dressing changes', 'Post-surgical wound care', 'Wound progress monitoring',
      'Blood pressure and vital signs monitoring', 'Prescribed intramuscular injections'],
     'Registered nurse specialising in wound care and post-operative support at home.'),
    ('Florence', 'Nabirye', Title.MIDWIFE, Council.UNMC, 'UNMC/RM/30987',
     'Diploma in Midwifery', 10, 'Mukono', Practice.HOSPITAL_AFFILIATED, 'verified',
     ["Mother's recovery assessments", 'Postpartum health monitoring', 'Breastfeeding support',
      'Newborn wellbeing checks'],
     'Midwife supporting mothers and newborns in the weeks after birth.'),
    ('Peter', 'Mugisha', Title.CLINICAL_OFFICER, Council.AHPC, 'AHPC/CO/11209',
     'Diploma in Clinical Medicine and Community Health', 5, 'Jinja', Practice.HOSPITAL_AFFILIATED, 'verified',
     ['Minor illness assessments', 'Medical follow-up visits', 'Diabetes monitoring',
      'Hypertension follow-up', 'Medication adherence monitoring'],
     'Clinical officer focused on chronic disease follow-up in Jinja and surroundings.'),
    ('Esther', 'Akello', Title.NURSE, Council.UNMC, 'UNMC/EN/52314',
     'Certificate in Nursing', 3, 'Gulu', Practice.HOSPITAL_AFFILIATED, 'verified',
     ['Mobility and daily living assistance', 'Blood pressure and vital signs monitoring',
      'Wound cleaning', 'Dressing changes', 'Prescribed intramuscular injections'],
     'Enrolled nurse caring for elderly patients at home.'),
    ('Brian', 'Tumusiime', Title.DOCTOR, Council.UMDPC, 'UMDPC/27650',
     'MBChB, MMed Paediatrics', 9, 'Mbarara', Practice.HOSPITAL_AFFILIATED, 'verified',
     ['Child wellness assessments', 'Growth and development monitoring',
      'Routine child health checkups', 'General paediatric consultations'],
     'Paediatrician offering home check-ups for children of all ages.'),
    ('Ronald', 'Ssemakula', Title.NURSE, Council.UNMC, 'UNMC/RN/61002',
     'Bachelor of Nursing Science', 2, 'Kampala', Practice.HOSPITAL_AFFILIATED, 'pending',
     ['Wound cleaning', 'Dressing changes'],
     'Recently registered nurse awaiting verification.'),
    ('Agnes', 'Nakato', Title.PHARMACIST, Council.PSU, 'PSU/P/4410',
     'Bachelor of Pharmacy', 4, 'Wakiso', Practice.HOSPITAL_AFFILIATED, 'rejected',
     ['Medication adherence monitoring', 'Medication and care plan reviews'],
     'Pharmacist offering medication reviews at home.'),
]

# (first, last, district, address, gender, date of birth)
PATIENTS = [
    ('Aisha', 'Nalwoga', 'Kampala', 'Ntinda, near Capital Shoppers', 'female', date(1990, 4, 12)),
    ('David', 'Kato', 'Wakiso', 'Kira, Mamerito Mugerwa Road', 'male', date(1958, 9, 3)),
    ('Mary', 'Achieng', 'Mukono', 'Seeta, behind the market', 'female', date(1996, 1, 25)),
    ('John', 'Byaruhanga', 'Mbarara', 'Kakoba, plot 14', 'male', date(1984, 6, 30)),
    ('Sylvia', 'Namatovu', 'Jinja', 'Walukuba, Main Street', 'female', date(1971, 11, 8)),
    ('Moses', 'Opio', 'Gulu', 'Pece, opposite the church', 'male', date(1949, 2, 17)),
]

# (name, type, district, address, email, phone, status)
HOSPITALS = [
    ('Kampala City Hospital', Hospital.FacilityType.GENERAL_HOSPITAL, 'Kampala',
     'Plot 5, Kira Road', 'info@kampalacityhospital.test', '+256414000101', 'approved'),
    ('Mukono Community Hospital', Hospital.FacilityType.GENERAL_HOSPITAL, 'Mukono',
     'Jinja Road, Mukono Town', 'info@mukonocommunity.test', '+256414000202', 'approved'),
    ('Mbarara Family Clinic', Hospital.FacilityType.CLINIC, 'Mbarara',
     'High Street, Mbarara', 'care@mbararafamily.test', '+256485000303', 'approved'),
    ('Wakiso Health Centre IV', Hospital.FacilityType.HEALTH_CENTRE_IV, 'Wakiso',
     'Wakiso Town Council', 'admin@wakisohc4.test', '+256414000404', 'pending'),
    ('Jinja Town Medical Centre', Hospital.FacilityType.HEALTH_CENTRE_IV, 'Jinja',
     'Main Street, Jinja', 'info@jinjatownmedical.test', '+256434000505', 'approved'),
    ('Gulu Community Hospital', Hospital.FacilityType.GENERAL_HOSPITAL, 'Gulu',
     'Pece Road, Gulu', 'info@gulucommunity.test', '+256471000606', 'approved'),
]

# (professional last name, hospital, position, department, years ago, status)
AFFILIATIONS = [
    ('Namugga', 'Kampala City Hospital', 'Consultant Physician', 'Internal Medicine', 6, 'approved'),
    ('Nabirye', 'Mukono Community Hospital', 'Senior Midwife', 'Maternity', 4, 'approved'),
    ('Tumusiime', 'Mbarara Family Clinic', 'Paediatrician', 'Paediatrics', 3, 'approved'),
    ('Ssemakula', 'Wakiso Health Centre IV', 'Ward Nurse', 'Surgical Ward', 1, 'pending'),
    ('Okello', 'Kampala City Hospital', 'Medical Officer', 'Outpatients', 5, 'approved'),
    ('Atim', 'Kampala City Hospital', 'Nursing Officer', 'Surgical Ward', 4, 'approved'),
    ('Mugisha', 'Jinja Town Medical Centre', 'Clinical Officer', 'Outpatients', 3, 'approved'),
    ('Akello', 'Gulu Community Hospital', 'Enrolled Nurse', 'General Ward', 2, 'approved'),
]

# Sample visit prices in UGX, by catalogue category. Only services without a
# price get one; prices set in the admin are never changed.
SAMPLE_PRICES = {
    'Elderly Care and Routine Checkups': 50_000,
    'Chronic Disease Follow-up': 60_000,
    'General Consultations': 70_000,
    'Wound Care and Dressing': 40_000,
    'Paediatric Care': 60_000,
    'Clinical Procedures': 80_000,
    'Post-Discharge Reviews': 70_000,
    'Injections': 30_000,
    'Postpartum Care': 60_000,
}
DEFAULT_SAMPLE_PRICE = 50_000

SLOT_TIMES = [(time(9, 0), time(11, 0)), (time(14, 0), time(16, 0))]
SLOT_DAYS = 14


def _email(first, last):
    return f'{first}.{last}@easydoctor.test'.lower()


class Command(BaseCommand):
    help = 'Fill the database with sample users, professionals, slots and appointments (development only).'

    def handle(self, *args, **options):
        priced = self._price_services()
        if priced:
            self.stdout.write(f'Set sample prices on {priced} service(s) that had none.')
        if User.objects.filter(email=ADMIN_EMAIL).exists():
            if priced:
                self.stdout.write('The rest of the sample data is already loaded.')
                return
            raise CommandError(
                'Sample data is already loaded (found the sample administrator). Nothing was changed.'
            )
        self.phone_counter = 0
        with transaction.atomic():
            self.admin = User.objects.create_superuser(
                ADMIN_EMAIL, PASSWORD, first_name='Sample', last_name='Administrator',
                phone_number=self._phone(),
            )
            self.pros = self._create_professionals()
            self._create_hospitals()
            self.patients = self._create_patients()
            self._create_slots()
            counts = self._create_appointments()

        self.stdout.write(self.style.SUCCESS('Sample data loaded.'))
        self.stdout.write(
            f'  {len(self.pros)} professionals, {len(self.patients)} patients, '
            f'{Hospital.objects.count()} hospitals, '
            f'{AvailabilitySlot.objects.count()} slots, {sum(counts.values())} appointments '
            f'({", ".join(f"{n} {s}" for s, n in counts.items())})'
        )
        self.stdout.write('')
        self.stdout.write(f'Every sample account uses the password: {PASSWORD}')
        self.stdout.write(f'  Administrator:  {ADMIN_EMAIL}')
        self.stdout.write(f'  Professional:   {_email("Sarah", "Namugga")}  (verified doctor, Kampala)')
        self.stdout.write(f'  Professional:   {_email("Ronald", "Ssemakula")}  (awaiting verification)')
        self.stdout.write(f'  Patient:        {_email("Aisha", "Nalwoga")}  (has appointments in several statuses)')
        self.stdout.write('  Other accounts follow the pattern firstname.lastname@easydoctor.test')

    # -- Helpers ----------------------------------------------------------

    def _phone(self):
        self.phone_counter += 1
        return f'+2567720{self.phone_counter:05d}'

    def _user(self, first, last, role):
        return User.objects.create_user(
            _email(first, last), PASSWORD, first_name=first, last_name=last,
            role=role, phone_number=self._phone(),
        )

    # -- Builders ---------------------------------------------------------

    def _price_services(self):
        """Give every unpriced service a sample price (booking fees are a percentage of it)."""
        count = 0
        for service in HomeCareService.objects.filter(price__isnull=True).select_related('category'):
            service.price = SAMPLE_PRICES.get(service.category.name, DEFAULT_SAMPLE_PRICE)
            service.save(update_fields=['price', 'updated_at'])
            count += 1
        return count

    def _create_professionals(self):
        pros = {}
        services = {s.name: s for s in HomeCareService.objects.all()}
        missing = {n for p in PROFESSIONALS for n in p[10]} - services.keys()
        if missing:
            raise CommandError(
                f'These catalogue services are missing: {", ".join(sorted(missing))}. '
                'Run "python manage.py seed_home_care_services" first.'
            )
        for (first, last, title, council, reg_no, qualification, years, district,
             practice, outcome, service_names, bio) in PROFESSIONALS:
            user = self._user(first, last, User.Role.HEALTHCARE_PROFESSIONAL)
            pro = ProfessionalProfile.objects.create(
                user=user, professional_title=title, professional_council=council,
                registration_number=reg_no, qualification=qualification,
                years_of_experience=years, district=district, practice_type=practice, bio=bio,
            )
            for name in service_names:
                ProfessionalService.objects.create(professional=pro, service=services[name])

            # Creating a profile opens a Pending check automatically.
            record = request_verification(pro) or pro.verification_records.open().get()
            source = f'{OFFICIAL_PORTAL_URL} - searched by registration number {reg_no}'
            if outcome == 'verified':
                record.record_decision(
                    status=VerificationStatus.VERIFIED, checked_by=self.admin,
                    source_reference=source, notes='Registration found and active on the portal.',
                    licence_expiry_date=timezone.localdate() + timedelta(days=365 + 30 * len(pros)),
                )
            elif outcome == 'rejected':
                record.record_decision(
                    status=VerificationStatus.REJECTED, checked_by=self.admin,
                    source_reference=source,
                    notes='No matching registration was found on the portal. Asked the professional to check the number.',
                )
            pros[last] = pro
        return pros

    def _create_hospitals(self):
        hospitals = {}
        for name, ftype, district, address, email, phone, status in HOSPITALS:
            hospital = Hospital.objects.create(
                name=name, facility_type=ftype, district=district, address=address,
                email=email, phone_number=phone,
                description=f'{name} serves patients in {district} and the surrounding area.',
            )
            if status == 'approved':
                hospital.approve()
            hospitals[name] = hospital

        today = timezone.localdate()
        for last, hospital_name, position, department, years_ago, status in AFFILIATIONS:
            affiliation = HospitalAffiliation.objects.create(
                hospital=hospitals[hospital_name], professional=self.pros[last],
                position=position, department=department,
                start_date=today - timedelta(days=365 * years_ago),
            )
            if status == 'approved':
                affiliation.approve()

    def _create_patients(self):
        patients = {}
        for first, last, district, address, gender, dob in PATIENTS:
            user = self._user(first, last, User.Role.PATIENT)
            PatientProfile.objects.create(
                user=user, district=district, address=address, gender=gender, date_of_birth=dob,
            )
            patients[first] = user
        return patients

    def _create_slots(self):
        """Two slots a day, Monday to Saturday, for the next two weeks, starting tomorrow."""
        tomorrow = kampala_now().date() + timedelta(days=1)
        for pro in self.pros.values():
            for offset in range(SLOT_DAYS):
                day = tomorrow + timedelta(days=offset)
                if day.weekday() == 6:  # Sunday off
                    continue
                for start, end in SLOT_TIMES:
                    AvailabilitySlot.objects.create(professional=pro, date=day, start_time=start, end_time=end)

    def _book(self, patient_first, pro_last, note='', skip=0):
        """Book the first open slot (after `skip` of them) that the patient is free for."""
        patient = self.patients[patient_first]
        pro = self.pros[pro_last]
        service = pro.service_assignments.first().service
        for slot in AvailabilitySlot.objects.open().filter(professional=pro).order_by('date', 'start_time')[skip:]:
            try:
                return appointment_services.request_appointment(
                    patient, professional=pro, slot=slot, service=service, notes=note,
                )
            except ValidationError:
                continue
        raise CommandError(f'No free slot found for {patient_first} with {pro_last}.')

    def _create_appointments(self):
        pro_user = {last: pro.user for last, pro in self.pros.items()}

        # Pending: waiting for the professional to respond.
        self._book('Aisha', 'Namugga', 'Persistent headaches for the past week.')
        self._book('David', 'Okello', 'Monthly blood sugar review, please.')
        self._book('Mary', 'Nabirye', 'Two weeks after delivery; would like a check for me and the baby.')

        # Accepted: upcoming confirmed visits.
        for patient, pro, note in [
            ('Sylvia', 'Mugisha', 'Blood pressure has been high on my home monitor.'),
            ('Aisha', 'Atim', 'Dressing change after a minor operation on my leg.'),
            ('John', 'Tumusiime', 'Routine check-up for my 3-year-old son.'),
        ]:
            appointment = self._book(patient, pro, note, skip=2)
            appointment_services.accept_appointment(pro_user[pro], appointment)

        # Rejected by the professional.
        appointment = self._book('David', 'Atim', 'Wound on my foot is not healing.', skip=4)
        appointment_services.reject_appointment(pro_user['Atim'], appointment)

        # Cancelled by the patient.
        appointment = self._book('Moses', 'Akello', 'Help with mobility exercises.')
        appointment_services.cancel_appointment(self.patients['Moses'], appointment, 'My daughter will take me to the clinic instead.')

        # Accepted, then cancelled by the professional.
        appointment = self._book('Mary', 'Namugga', 'Follow-up on my blood test results.', skip=6)
        appointment_services.accept_appointment(pro_user['Namugga'], appointment)
        appointment_services.professional_cancel_appointment(
            pro_user['Namugga'], appointment, 'I have been called in for an emergency at the hospital that day.',
        )

        # Completed visits in the past (see the module docstring).
        for days_ago, (patient, pro, note) in zip((3, 6, 10), [
            ('Aisha', 'Atim', 'Wound cleaning after a cut on my hand.'),
            ('John', 'Tumusiime', 'Growth check for my daughter.'),
            ('Moses', 'Akello', 'Blood pressure check.'),
        ]):
            appointment = self._book(patient, pro, note, skip=8)
            appointment_services.accept_appointment(pro_user[pro], appointment)
            past_day = kampala_now().date() - timedelta(days=days_ago)
            AvailabilitySlot.objects.filter(pk=appointment.slot_id).update(date=past_day)
            Appointment.objects.filter(pk=appointment.pk).update(
                date=past_day, status=AppointmentStatus.COMPLETED,
            )
            appointment.refresh_from_db()
            notify.appointment_completed(appointment)

        return {
            AppointmentStatus(s).label.lower(): Appointment.objects.filter(status=s).count()
            for s in AppointmentStatus.values
        }
