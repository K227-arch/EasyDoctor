from django.core.management.base import BaseCommand
from translation import engine
from translation.models import TranslationCache

UI_STRINGS = [
    # _navbar.html
    "Home",
    "About",
    "Services",
    "How It Works",
    "Log out",
    "My dashboard",
    "Login",
    "Get Started",
    # patients/dashboard.html
    "Upcoming appointment",
    "Pending request",
    "Unread notification",
    "Your next visits",
    "View all",
    "You have no upcoming visits.",
    "Find a professional",
    "Find healthcare services",
    "Explore the care available at home.",
    "Find a professional",
    "Search verified professionals near you.",
    "View my appointments",
    "Check requests and upcoming visits.",
    # professionals/dashboard.html
    "Pending request",
    "Accepted appointment",
    "Upcoming visit",
    "Unread notification",
    "Recent appointment requests",
    "View all",
    "You have no pending requests.",
    "Upcoming appointments",
    "You have no upcoming visits.",
    "Booking readiness",
    "Patients can find you and request your open time slots.",
    "Patients can find you, but you have no open time slots to book.",
    "Patients cannot find you yet. Complete the steps below.",
    "Registration verified by EasyDoctor",
    "Offer at least one service",
    "Add open time slots",
]

NON_ENGLISH = ['ach', 'lgg', 'lug', 'nyn', 'teo']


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
