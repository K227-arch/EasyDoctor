"""
Rule-based navigation assistant for EasyDoctor.
No LLM — answers are matched from a knowledge base and returned instantly.
"""
import re

# ---------------------------------------------------------------------------
# Knowledge base: (patterns, answer) pairs
# Patterns are matched case-insensitively against the user's message.
# The first match wins.
# ---------------------------------------------------------------------------

_KB = [
    # --- Booking / appointments ---
    (
        [r'book', r'appointment', r'request.*visit', r'visit.*request', r'schedule'],
        (
            "To book an appointment:\n"
            "1. Go to **Find Professionals** in the sidebar.\n"
            "2. Search by district or service, then open a professional's profile.\n"
            "3. Pick an available time slot and click **Request appointment**.\n"
            "4. Fill in your address and notes, then submit.\n"
            "You'll get a notification once the professional responds."
        ),
    ),
    # --- Cancel appointment ---
    (
        [r'cancel.*appointment', r'appointment.*cancel'],
        (
            "To cancel an appointment:\n"
            "1. Open **Appointments** from the sidebar.\n"
            "2. Find the appointment you want to cancel.\n"
            "3. Click **Cancel** and give a brief reason.\n"
            "Note: you can only cancel appointments that are still Pending or Accepted."
        ),
    ),
    # --- View appointments ---
    (
        [r'my appointment', r'view appointment', r'see appointment', r'appointment.*list', r'appointment.*status'],
        (
            "Your appointments are under **Appointments** in the sidebar. "
            "You can filter by status — All, Pending, Accepted, Completed, or Cancelled."
        ),
    ),
    # --- Profile ---
    (
        [r'profile', r'personal detail', r'update.*info', r'change.*name', r'change.*phone', r'edit.*profile'],
        (
            "To update your profile:\n"
            "1. Click your name in the top-right corner and select **Profile**, or go to Profile in the sidebar.\n"
            "2. Edit your personal details, contact info, or district.\n"
            "3. Click **Save changes**.\n"
            "Your email address cannot be changed here — contact EasyDoctor support."
        ),
    ),
    # --- Language preference ---
    (
        [r'language', r'translate', r'luganda', r'acholi', r'lugbara', r'runyankole', r'ateso'],
        (
            "To change the app language:\n"
            "1. Go to your **Profile** page.\n"
            "2. Scroll to the **Language preference** section.\n"
            "3. Choose from English, Luganda, Acholi, Lugbara, Runyankole, or Ateso.\n"
            "4. Click **Save language**.\n"
            "The dashboard and navigation will switch to your chosen language."
        ),
    ),
    # --- Password ---
    (
        [r'password', r'change.*pass', r'reset.*pass'],
        (
            "To change your password:\n"
            "1. Go to your **Profile** page.\n"
            "2. Click **Change password** on the right side.\n"
            "3. Enter your current password and your new password twice.\n"
            "If you've forgotten your password, use the **Forgot password** link on the login page."
        ),
    ),
    # --- Notifications ---
    (
        [r'notification', r'alert', r'unread', r'bell'],
        (
            "Notifications are accessed via the **bell icon** in the top bar, or under **Notifications** in the sidebar. "
            "You can mark individual notifications as read, or use **Mark all as read** to clear them all."
        ),
    ),
    # --- Find professionals / search ---
    (
        [r'find.*professional', r'search.*professional', r'professional.*search', r'find.*doctor', r'find.*nurse', r'find.*health'],
        (
            "To find a healthcare professional:\n"
            "1. Click **Find Professionals** in the sidebar.\n"
            "2. Filter by district, service, professional category, or availability date.\n"
            "3. Click a professional's name to see their full profile, services, and available time slots."
        ),
    ),
    # --- Services / find healthcare ---
    (
        [r'service', r'find.*health.*care', r'healthcare.*service', r'what.*offer', r'available.*service'],
        (
            "To browse available healthcare services:\n"
            "1. Click **Find Healthcare** in the sidebar.\n"
            "2. Services are grouped by category (e.g. nursing, physiotherapy, home care).\n"
            "3. Click a service to see professionals who offer it."
        ),
    ),
    # --- Dashboard ---
    (
        [r'dashboard', r'home.*page', r'main.*page', r'overview'],
        (
            "Your **Dashboard** is the first page after logging in. It shows:\n"
            "• Upcoming appointments\n"
            "• Pending requests\n"
            "• Unread notifications\n"
            "• Quick links to find care and view appointments."
        ),
    ),
    # --- Login / logout ---
    (
        [r'log.*in', r'sign.*in', r'login'],
        (
            "To log in, go to the **Login** page and enter your email address and password. "
            "If you don't have an account yet, click **Get Started** to register as a patient or healthcare professional."
        ),
    ),
    (
        [r'log.*out', r'sign.*out', r'logout'],
        (
            "To log out, click your name in the top-right corner and select **Log out**, "
            "or use the **Log out** button at the bottom of the sidebar."
        ),
    ),
    # --- Register ---
    (
        [r'register', r'sign.*up', r'create.*account', r'new.*account'],
        (
            "To create an account:\n"
            "1. Click **Get Started** on the home page.\n"
            "2. Choose **Patient** or **Healthcare Professional**.\n"
            "3. Fill in your details and submit.\n"
            "Professional accounts require verification before patients can find you."
        ),
    ),
    # --- Professional: availability / slots ---
    (
        [r'availab', r'time slot', r'slot', r'schedule.*time', r'open.*time'],
        (
            "To manage your availability (professionals only):\n"
            "1. Go to **Availability** in the sidebar.\n"
            "2. Click **Add slot** to add a date and time range.\n"
            "3. You can edit or delete slots as long as they haven't been booked.\n"
            "Patients can only request appointments for open, future slots."
        ),
    ),
    # --- Professional: services ---
    (
        [r'my service', r'offer.*service', r'add.*service', r'professional.*service'],
        (
            "To manage services you offer (professionals only):\n"
            "1. Go to **Services** in the sidebar.\n"
            "2. Check the services you provide and uncheck those you don't.\n"
            "3. Click **Save services**.\n"
            "You must offer at least one service and have a verified registration before patients can find you."
        ),
    ),
    # --- Verification ---
    (
        [r'verif', r'verified', r'registration.*check', r'pending.*verif'],
        (
            "Verification is handled by EasyDoctor administrators. After you register as a professional:\n"
            "1. Your registration number is checked against your professional council.\n"
            "2. You'll receive a notification once verified.\n"
            "3. Until verified, patients cannot find or book you.\n"
            "Contact EasyDoctor support if your verification is taking longer than expected."
        ),
    ),
    # --- Contact / support ---
    (
        [r'contact', r'support', r'help.*email', r'reach.*easydoctor', r'admin'],
        (
            "For support, contact EasyDoctor at **info@easydoctor.ug** or reach out to an administrator through the platform."
        ),
    ),
    # --- What is EasyDoctor ---
    (
        [r'what is easydoctor', r'about easydoctor', r'what does.*do', r'how does.*work'],
        (
            "EasyDoctor is a platform in Uganda that connects patients with verified healthcare professionals "
            "who provide care at home — from nursing and physiotherapy to general consultations. "
            "Patients search for professionals, book appointments, and receive visits at their location."
        ),
    ),
    # --- Greeting ---
    (
        [r'^hi\b', r'^hello\b', r'^hey\b', r'^good\s*(morning|afternoon|evening)', r'^howdy'],
        (
            "Hello! I'm the EasyDoctor Assistant. I can help you navigate the app — "
            "try asking things like:\n"
            "• \"How do I book an appointment?\"\n"
            "• \"Where is my profile?\"\n"
            "• \"How do I change my language?\"\n"
            "• \"How do I add availability slots?\""
        ),
    ),
    # --- Thanks ---
    (
        [r'thank', r'thanks', r'great', r'perfect', r'helpful'],
        "You're welcome! Let me know if there's anything else I can help you with.",
    ),
]

# Compile all patterns once at import time
_COMPILED_KB = [
    ([re.compile(p, re.IGNORECASE) for p in patterns], answer)
    for patterns, answer in _KB
]

_FALLBACK = (
    "I can help you navigate EasyDoctor. Try asking about:\n"
    "• Booking or cancelling appointments\n"
    "• Finding healthcare professionals\n"
    "• Your profile or password\n"
    "• Notifications\n"
    "• Availability and services (for professionals)\n"
    "• Language preferences"
)


def get_response(message: str) -> str:
    """Return the best-matching navigation answer for the given message."""
    text = message.strip()
    for patterns, answer in _COMPILED_KB:
        if any(p.search(text) for p in patterns):
            return answer
    return _FALLBACK
