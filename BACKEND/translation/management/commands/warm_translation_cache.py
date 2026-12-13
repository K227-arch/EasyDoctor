from django.core.management.base import BaseCommand
from translation import engine
from translation.models import TranslationCache

UI_STRINGS = [
    # Navbar / public
    "Home",
    "About",
    "Services",
    "How It Works",
    "Login",
    "Log out",
    "Get Started",
    "My dashboard",
    "Admin",
    "EasyDoctor website",
    "Open menu",
    "Close menu",
    # Sidebar — shared
    "Overview",
    "Notifications",
    "My Profile",
    "Change password",
    # Patient sidebar
    "Find Healthcare",
    "Find Professionals",
    "My Appointments",
    # Professional sidebar
    "Appointments",
    "My Availability",
    "My Services",
    "Hospital Affiliations",
    # Admin sidebar
    "Administration",
    "Users",
    "Verification",
    "Hospitals",
    "Affiliations",
    "Reports",
    # Patient dashboard
    "Book a home visit",
    "Upcoming visits",
    "View all",
    "No upcoming visits",
    "Upcoming",
    "Pending",
    "Completed",
    # Find healthcare
    "Explore",
    "Book",
    # Notifications
    "Mark all as read",
    "All",
    "Unread",
    "No notifications",
    # Appointments
    "Request appointment",
    "Cancel",
    "Accept",
    "Reject",
    "Complete",
    "No appointments",
    "Status",
    "Date",
    "Time",
    "Service",
    "Professional",
    # Profile
    "Save changes",
    "Save language",
    "Language preference",
    "Personal details",
    "Contact and location",
    "Password",
    "Email address",
    "Phone number",
    "District",
    "Address",
    "First name",
    "Last name",
    "Date of birth",
    "Gender",
    # Professional
    "Profile photo and biography",
    "Qualification and experience",
    "Booking readiness",
    "Registration verified by EasyDoctor",
    "Offer at least one service",
    "Add open time slots",
    # Auth
    "Register",
    "Sign up",
    "Sign in",
    "Forgot password",
    "Reset password",
    # General
    "Save",
    "Delete",
    "Edit",
    "View",
    "Search",
    "Filter",
    "Loading",
    "Error",
    "Success",
    "Back",
    "Next",
    "Previous",
    "Submit",
    "Send",
    "No results found",
    "Page not found",
    "Access denied",
    "Join as a Professional",
    # AppointmentsPage
    "My appointments",
    "Your home visit requests and where each one is.",
    "Requested",
    "Awaiting reply",
    "Accepted",
    "Cancelled",
    "Declined",
    "Visit",
    "Cancel this appointment?",
    "Reason",
    "(optional)",
    "Keep appointment",
    "Cancel appointment",
    "You have no",
    "appointments.",
    "You have not requested any appointments yet.",
    "Show all",
    "New request",
    "Please complete your profile before managing appointments.",
    # ProfessionalSearchPage
    "Verified",
    "Filters",
    "Clear all",
    "Clear all filters",
    "No professionals match your search",
    "No professionals available yet",
    "Next slot",
    "Check your filters",
    # HomePage
    "Home healthcare in Uganda",
    "Find Trusted Care.",
    "Connect with Professionals.",
    "Access trusted healthcare professionals who bring quality healthcare services to your home.",
    "Explore Services",
    "Verified professionals",
    "Visits at a time that suits you",
    "Care in your own home",
    "About EasyDoctor",
    "Quality healthcare, brought to your door",
    "EasyDoctor connects patients with verified healthcare professionals who offer home healthcare services. Instead of travelling and waiting at a facility, you can find the right professional and receive care in the comfort of your home.",
    "For healthcare professionals, EasyDoctor opens up flexible work: choose the services you offer, set your own availability and reach patients who need you.",
    "For patients and families",
    "For healthcare professionals",
    "Professionals verified before they appear on EasyDoctor",
    "A wide range of care at home",
    "Visits at a time that works for you",
    "Flexible work that fits your schedule",
    "Offer the services within your scope",
    "Connect with patients in your area",
    "Home healthcare services",
    "Care for every stage of life",
    "Choose from a range of services delivered by qualified professionals in your home.",
    "Our home healthcare services will be listed here soon.",
    "How it works",
    "Care at home in three simple steps",
    "Find a Service",
    "Choose the healthcare service you need.",
    "Connect with a Professional",
    "Browse verified professionals offering that service.",
    "Book a Home Visit",
    "Select an available time and request an appointment.",
    "Ready for care at home, or ready to provide it?",
    "Patients can find trusted professionals for home visits. Healthcare professionals can join EasyDoctor and work on their own schedule.",
    "Find Healthcare",
    # LoginPage
    "Welcome back",
    "Log in to your EasyDoctor account.",
    "Forgot your password?",
    "Log in",
    "New to EasyDoctor?",
    "Create an account",
    # NotificationsPage
    "Request sent",
    "New request",
    "Visit accepted",
    "Visit completed",
    "Request declined",
    "Cancelled by professional",
    "Cancelled by patient",
    "Cancelled by EasyDoctor",
    "Upcoming visit",
    "You're all caught up",
    "Today",
    "Yesterday",
    "Earlier",
    "Newer",
    "Older",
    # PatientDashboardPage
    "Welcome",
    "Your home visits at a glance.",
    "Please complete your profile with your district before requesting appointments.",
]

NON_ENGLISH = ['ach', 'lgg', 'lug', 'nyn', 'teo', 'swa']


class Command(BaseCommand):
    help = 'Pre-warm the translation cache for all UI strings and non-English languages.'

    def handle(self, *args, **options):
        # Deduplicate while preserving order
        seen = set()
        strings = []
        for s in UI_STRINGS:
            if s not in seen:
                seen.add(s)
                strings.append(s)

        total = len(strings) * len(NON_ENGLISH)
        done = 0
        self.stdout.write(f'Warming translation cache: {len(strings)} strings x {len(NON_ENGLISH)} languages = {total} pairs.')
        for lang in NON_ENGLISH:
            for text in strings:
                translated = engine.translate(text, lang)
                obj, created = TranslationCache.objects.get_or_create(
                    source_text=text,
                    target_language=lang,
                    defaults={'translated_text': translated},
                )
                done += 1
                status = 'NEW' if created else 'EXISTS'
                self.stdout.write(f'  [{done}/{total}] [{lang}] [{status}] {text!r} -> {obj.translated_text!r}')
        self.stdout.write(self.style.SUCCESS(f'Done. {done} pairs processed.'))
