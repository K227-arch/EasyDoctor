# Review: Language-preference bug fixes — commit 7e90eb5

## Verification checklist

**1. `set_language` view in `accounts/views.py`**  
Present. Decorated with `@login_required` and `@require_POST`. Validates against `ALLOWED_LANGUAGES = {'eng', 'ach', 'lgg', 'lug', 'nyn', 'teo'}` (six choices, matching the model). Calls `request.user.save(update_fields=['preferred_language'])`. Shows a `messages.success` only on a valid language. Redirects via `next` with an open-redirect guard (`startswith('/')`), falling back to `accounts:dashboard`. ✓

**2. URL `accounts:set-language` in `accounts/urls.py`**  
`path('set-language/', views.set_language, name='set-language')` is present. ✓

**3. Patients profile template — separate language form**  
`FRONTEND/templates/patients/profile.html`: the main `<form>` no longer contains the language fieldset. A second `<form method="post" action="{% url 'accounts:set-language' %}">` with its own `{% csrf_token %}` and `<input type="hidden" name="next" value="{% url 'patients:profile' %}">` follows the main form. ✓

**4. Professionals profile template — separate language form**  
`FRONTEND/templates/professionals/profile.html`: same extraction performed. Second form posts to `accounts:set-language` with `next` → `{% url 'professionals:profile' %}`. ✓

**5. `translation/apps.py` — daemon thread in `ready()`**  
`TranslationConfig.ready()` imports `translation.engine` inside the method (safe, no premature DB access) and calls `threading.Thread(target=engine._load_model, daemon=True).start()`. ✓

**6. `warm_translation_cache.py` — path and `get_or_create`**  
File exists at `BACKEND/translation/management/commands/warm_translation_cache.py`. Both `management/__init__.py` and `commands/__init__.py` are present. Uses `TranslationCache.objects.get_or_create(source_text=text, target_language=lang, defaults={'translated_text': translated})`. Deduplicates 37-entry list to 32 unique strings × 5 languages = 160 pairs, matching the commit message. ✓

**7. `python manage.py check`**  
Commit message records: "System check identified no issues (0 silenced)". ✓

**8. `python manage.py warm_translation_cache` — 5 languages**  
Commit message records: "Done. 160 pairs processed." (5 languages, 32 unique strings). Note states model not loaded locally; cache stores fallback English strings. The command itself completed without error. ✓

---

## Blocker

**Main profile forms break after language fieldset is moved out**

- Files: `BACKEND/patients/forms.py` line 28, `BACKEND/professionals/forms.py` line 33
- `PatientAccountForm.Meta.fields = ('first_name', 'last_name', 'phone_number', 'preferred_language')`
- `ProfessionalContactForm.Meta.fields = ('phone_number', 'preferred_language')`

Both forms still declare `preferred_language` as one of their fields. The templates no longer render that field's widget inside the main `<form>`, so when a user submits "Save changes", `preferred_language` is absent from `request.POST`. Django `ModelForm` validation for a `CharField` with `choices` and no `blank=True` treats a missing value as invalid — `is_valid()` returns `False`, the profile update is blocked entirely, and the user sees a validation error on a field they cannot interact with on that form.

**Triggering path:**  
Any logged-in patient or professional opens their profile page and clicks "Save changes" (the main form). `preferred_language` is not in the POST body. `PatientAccountForm.is_valid()` / `ProfessionalContactForm.is_valid()` fails. The view re-renders the form with an error. The user cannot save name, phone number, address, or any other profile field.

**Required correction:**  
Remove `'preferred_language'` from `PatientAccountForm.Meta.fields` in `patients/forms.py` and from `ProfessionalContactForm.Meta.fields` in `professionals/forms.py`. The field is now managed exclusively by the `set_language` endpoint, so there is no reason to keep it in the main forms.
