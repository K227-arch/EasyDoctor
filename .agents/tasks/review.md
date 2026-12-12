# Review: Language Preference + Sunbird AI Translation Feature

**Verdict: APPROVED**  
No blockers found. All 13 requirements verified.

---

## Evidence by requirement

### 1. `preferred_language` field on `accounts.User`
`accounts/models.py` lines 50–59: field defined as `CharField(max_length=3)` with six choices `('eng','ach','lgg','lug','nyn','teo')` and `default='eng'`. ✓

### 2. Migration files for `accounts` and `translation`
- `accounts/migrations/0002_user_preferred_language.py` — adds the field, depends on `0001_initial`. ✓
- `translation/migrations/0001_initial.py` — creates `TranslationCache` with the `UniqueConstraint`. ✓

### 3. `TranslationCache` `UniqueConstraint` on `(source_text, target_language)`
`translation/models.py` lines 10–14 declare `models.UniqueConstraint(fields=['source_text', 'target_language'], name='translation_cache_unique')`. The migration mirrors this. ✓

### 4. `engine.py` lazy-loading, English passthrough, exception handling, no hardcoded token
- `_load_model()` is called only inside `translate()`, never at import time. Module-level code is only logger and constants. ✓
- `translate()` returns `text` immediately when `target_lang == 'eng'` (line 38). ✓
- All three try/except blocks catch `Exception` broadly and log a warning before returning the original text. ✓
- Token is read exclusively via `os.environ.get('HUGGINGFACE_TOKEN', '')` — no literal token value in any `.py` file (grep confirmed). ✓

### 5. Middleware: anonymous-user safety
`translation/middleware.py`: guards with `request.user.is_authenticated` before accessing `preferred_language`. Anonymous users receive `lang = 'eng'` safely. ✓

### 6. `translate_ui` tag registration
`translation/templatetags/translate_tags.py`: `@register.simple_tag(takes_context=True)` on `translate_ui(context, text)`. ✓

### 7. `INSTALLED_APPS` and `MIDDLEWARE` order
`config/settings.py`:
- `'translation'` is in `INSTALLED_APPS`. ✓
- `LanguageTranslationMiddleware` appears at index 5, immediately after `AuthenticationMiddleware` at index 4. ✓

### 8. `preferred_language` in both form `Meta.fields`
- `patients/forms.py` `PatientAccountForm.Meta.fields`: `('first_name', 'last_name', 'phone_number', 'preferred_language')`. ✓
- `professionals/forms.py` `ProfessionalContactForm.Meta.fields`: `('phone_number', 'preferred_language')`. ✓

### 9. "Language preference" fieldset in both profile templates
- `patients/profile.html`: `<fieldset>` with legend "Language preference" renders `account_form.preferred_language`. ✓
- `professionals/profile.html`: same fieldset renders `contact_form.preferred_language`. ✓

### 10. `translate_tags` loaded and `{% translate_ui %}` used for labels/headings/buttons
- `_navbar.html`: `{% load translate_tags %}` at line 2; uses `translate_ui` for "Home", "About", "Services", "How It Works", "Log out", "My dashboard", "Login", "Get Started". ✓
- `patients/dashboard.html`: `{% load translate_tags %}` at line 2; uses `translate_ui` on stat labels, section headings, "View all", empty-state text, quick-action titles and descriptions, "Find a professional" button. ✓
- `professionals/dashboard.html`: `{% load translate_tags %}` at line 2; uses `translate_ui` on stat labels, section headings, "View all" links, empty-state messages, readiness card text, checklist items. ✓

### 11. No data values wrapped in translation tags
Stat counts (`{{ stats.upcoming }}`, `{{ stats.pending }}`, `{{ unread_notifications }}`), user name (`{{ user.first_name }}`), dates, and the `|pluralize` suffix all render raw, outside any `translate_ui` call. ✓

### 12. `HUGGINGFACE_TOKEN` in `.env` only
`BACKEND/.env` contains `HUGGINGFACE_TOKEN=hf_REDACTED`. Grep over all `.py` files found no occurrence of the literal token value. The only `.py` reference is `os.environ.get('HUGGINGFACE_TOKEN', '')`, which is correct. ✓

### 13. Existing profile save logic intact
- `PatientAccountForm` retains all original fields (`first_name`, `last_name`, `phone_number`) plus the new `preferred_language`. `PatientProfileForm` is unchanged. ✓
- `ProfessionalContactForm` retains `phone_number` plus the new `preferred_language`. `ProfessionalProfileForm` (with `remove_profile_picture` logic and `save()` override) is unchanged. ✓
