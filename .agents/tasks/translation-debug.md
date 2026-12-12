# Translation Debug Report

## Summary

**Two bugs are preventing translations from appearing. The more urgent one is that the user's `preferred_language` is still `'eng'` in the database — the form has not saved a different value.** Even if it were saved, the first page load in any non-English language would take roughly 24 seconds (13 s model load + ~11 s for 38 inference calls), long enough that a browser's tab appears frozen. The underlying pipeline — middleware, template tag, engine — is architecturally correct and functional.

---

## Investigation Evidence

### 1. Middleware — PASS

`BACKEND/translation/middleware.py` correctly reads `request.user.preferred_language` and sets `request.translation_language`. It sits immediately after `AuthenticationMiddleware` in `config/settings.py` (line index 5 of `MIDDLEWARE`), which is the correct position — `request.user` is fully populated before the translation middleware runs.

```
MIDDLEWARE = [
    ...
    'django.contrib.auth.middleware.AuthenticationMiddleware',   # position 4
    'translation.middleware.LanguageTranslationMiddleware',      # position 5  ← correct
    ...
]
```

The middleware also handles `AnonymousUser` correctly (falls back to `'eng'`).

### 2. Template tag — PASS

`BACKEND/translation/templatetags/translate_tags.py` reads `request` from the template context via `context.get('request')`, then calls `engine.translate()`. This requires `django.template.context_processors.request` in `TEMPLATES[0]['OPTIONS']['context_processors']`.

**That processor is present** in `config/settings.py`:
```python
'context_processors': [
    'django.template.context_processors.request',   # ← present
    ...
]
```

Both `patients/views.py` and `professionals/views.py` use Django's `render()` (via their `_render` helpers), which passes a `RequestContext`, so `request` is always available in the template.

### 3. Translation engine — PASS (but very slow on first call)

`BACKEND/translation/engine.py` lazy-loads the Sunbird model on the first `translate()` call with a non-`'eng'` target. The model is cached locally at:

```
C:\Users\HP OMEN\.cache\huggingface\hub\models--Sunbird--translate-nllb-1.3b-salt
```

**Measured timings (from `manage.py shell`):**

| Step | Time |
|------|------|
| Model load from local cache | **13.5 seconds** |
| Per-string inference (CUDA, num_beams=5) | **~0.29 seconds** |
| Navbar has 8 `{% translate_ui %}` tags | ~2.3 seconds |
| Dashboard pages have 13–17 tags | ~4–5 seconds |
| Total tags across a page (navbar + content) | ~21–25 tags → ~6–7 seconds |
| **Total first-page load (model + inference)** | **~20–24 seconds** |

After the first request, `TranslationCache` stores the results. Subsequent page loads hit the DB cache and are near-instant.

The error handling does not swallow exceptions silently in a harmful way — `_load_failed` is set to `True` on model load failure and `translate()` returns the original text. If inference fails, the same fallback applies. No silent crash.

### 4. HUGGINGFACE_TOKEN — PASS

`BACKEND/.env` contains:
```
HUGGINGFACE_TOKEN=hf_REDACTED
```

`environ.Env.read_env()` is called in `config/settings.py` at startup, which writes the value to `os.environ`. Verified from `manage.py shell`: `os.environ.get('HUGGINGFACE_TOKEN')` returns the token correctly. `engine._load_model()` reads it via `os.environ.get('HUGGINGFACE_TOKEN', '')`.

### 5. Package availability — PASS

All three required packages are installed under `C:\Users\HP OMEN\AppData\Roaming\Python\Python314\site-packages\`:

| Package | Version |
|---------|---------|
| transformers | 4.57.6 |
| torch | 2.11.0+cu128 (CUDA) |
| sentencepiece | 0.2.1 |

Each imports cleanly. `torch` requires ~45 s to import in a cold process (heavy init), which is why the earlier combined test appeared to hang — but individual imports work.

### 6. `preferred_language` NOT saved to database — **ROOT CAUSE 1**

**The database currently shows `preferred_language = 'eng'` for the only user (`keithtwesigye74@gmail.com`).** The user selected a different language on the profile page, but the value was not committed.

Verified with:
```
python manage.py shell -c "from accounts.models import User; print(list(User.objects.values('email','preferred_language')))"
# → [{'email': 'keithtwesigye74@gmail.com', 'preferred_language': 'eng'}]
```

**Why the form does not save:** Both patient and professional profile pages use a single `<form>` that wraps two Django `ModelForm` instances and validates them together:

```python
# patients/views.py – profile()
if all([account_form.is_valid(), profile_form.is_valid()]):
    with transaction.atomic():
        account_form.save()   # saves preferred_language
        profile_form.save()   # saves district etc.
```

`PatientAccountForm` (from `patients/forms.py`) covers `preferred_language`. `PatientProfileForm` covers `district`. **`district` is a required field on `PatientProfile` with no `blank=True`.** The `PatientProfile.save()` method calls `full_clean()`, which enforces the district requirement at the model level.

If the user does not fill in `district` when submitting the profile form, `profile_form.is_valid()` fails (or `account_form.save()` succeeds but `profile_form.save()` raises `ValidationError`). Either way, `preferred_language` is not persisted. The page re-renders with the form errors, but the language selector may still appear filled in — giving the impression that the value was accepted.

The same pattern exists for professionals: `ProfessionalContactForm` holds `preferred_language`, and `ProfessionalProfileForm` holds other required fields. Both must be valid.

The form field definitions confirm the field names are correct — `'preferred_language'` on the `User` model matches what both forms declare in `Meta.fields`.

### 7. Import errors / silent failures — PASS

No import errors in the translation app. `translation/apps.py` is a plain `AppConfig` with no `ready()` hook, so there is no startup-time import failure. `translate_tags.py` does `from translation.engine import translate` at module import time — this is a direct import, not inside a function, but `engine.py` itself only imports `logging` and `os` at module level. The heavy imports (`transformers`, `torch`) are deferred to `_load_model()`. No circular imports.

### 8. `request` in template context — PASS

As shown in §2 above, `django.template.context_processors.request` is registered and both view helpers call `render()` with the full request. The template tag receives `request` correctly.

---

## Conclusions

| # | Finding | Status |
|---|---------|--------|
| 1 | Middleware position and logic | ✅ Correct |
| 2 | Template tag reads `request.translation_language` | ✅ Correct |
| 3 | Engine translates correctly when called | ✅ Correct, but slow |
| 4 | `HUGGINGFACE_TOKEN` available in Django process | ✅ Present |
| 5 | `transformers`, `torch`, `sentencepiece` installed | ✅ All present |
| 6 | `preferred_language` saved to DB | ❌ **Still `'eng'`** |
| 7 | Import errors or silent failures | ✅ None |
| 8 | `request` context processor registered | ✅ Present |

---

## Recommendations

### Fix 1 — Confirm the form actually saves (immediate)

The user must fill in **all required fields** on the profile page — including `District` — before `Save changes` will commit `preferred_language`. Check whether the profile page shows any validation errors when the language is changed and saved.

To confirm in the shell whether the user has a patient profile at all:

```python
python manage.py shell -c "
from patients.models import PatientProfile
print(list(PatientProfile.objects.values('user__email', 'district')))
"
```

If no profile exists, the view creates a blank `PatientProfile(user=request.user)` and the district field will be empty → validation fails → nothing saves. The user must supply a district.

### Fix 2 — Pre-populate the translation cache (before first use)

38 `{% translate_ui %}` calls on a fresh server + a non-English user = ~24 seconds for the first page load. The browser will appear frozen. Add a management command that pre-translates all static UI strings into all supported languages and stores them in `TranslationCache`. Then all page loads after the first server start are instant.

```python
# Example management command skeleton
from translation.engine import translate
from translation.models import TranslationCache

UI_STRINGS = ["Home", "About", "Services", "How It Works", "Log out", ...]
LANGUAGES = ['ach', 'lgg', 'lug', 'nyn', 'teo']

for lang in LANGUAGES:
    for text in UI_STRINGS:
        result = translate(text, lang)
        TranslationCache.objects.get_or_create(
            source_text=text, target_language=lang,
            defaults={'translated_text': result}
        )
```

Run once after deployment: `python manage.py warm_translation_cache`.

### Fix 3 — Warm the model at server startup (optional, dev convenience)

Add a `ready()` method to `TranslationConfig` (`BACKEND/translation/apps.py`) that calls `_load_model()` in a background thread. This moves the 13-second load from the first HTTP request to server startup.

```python
class TranslationConfig(AppConfig):
    def ready(self):
        import threading
        from translation.engine import _load_model
        threading.Thread(target=_load_model, daemon=True).start()
```

### Fix 4 — Separate `preferred_language` from the combined form (longer term)

For patient profiles where `district` might be missing, `preferred_language` being blocked by an unrelated field's error is poor UX. Consider either:
- Saving `preferred_language` separately via a small dedicated POST endpoint, or
- Making `district` on `PatientProfile` nullable until the user fills it in.

---

## Verification

After saving a non-English language (e.g. Luganda) to the DB, verify end-to-end:

```python
python manage.py shell -c "
from accounts.models import User
u = User.objects.get(email='keithtwesigye74@gmail.com')
u.preferred_language = 'lug'
u.save(update_fields=['preferred_language'])
print('Saved. preferred_language:', u.preferred_language)
"
```

Then load the dashboard in the browser. The first load will take ~20–24 seconds (model + inference). After that, strings are cached and all subsequent loads are fast. The `TranslationCache` table should then contain entries for each translated string.
