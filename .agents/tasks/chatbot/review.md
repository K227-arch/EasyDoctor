# Chatbot Implementation Review

## Build evidence
Commit message records: `python manage.py check -> System check identified no issues (0 silenced)`. ✓

---

## Check 1 — `manage.py check` output
Recorded as 0 issues. ✓

---

## Check 2 — Lazy-load + daemon-thread pattern vs translation app

`chatbot/apps.py` is a line-for-line mirror of `translation/apps.py`:
- Same `sys.argv` guard.
- Same `threading.Thread(target=engine._load_model, daemon=True).start()` call.
- `engine._load_model()` uses an identical `_lock`-protected `_load_attempted` flag to prevent double-loading.
- `generate_response()` calls `_load_model()` for the lazy path, then checks `_model is None` before proceeding.

Pattern match: ✓

---

## Check 3 — SSE view (StreamingHttpResponse, X-Accel-Buffering, @login_required)

`chatbot/views.py`:
- `@login_required` decorator on `chat_view` (line 13). ✓
- `@require_POST` enforced (line 14). ✓
- `StreamingHttpResponse(event_stream(), content_type='text/event-stream')` (line 55). ✓
- `response['X-Accel-Buffering'] = 'no'` (line 56). ✓
- `response['Cache-Control'] = 'no-cache'` (line 55). ✓
- Error and empty-body paths also return `StreamingHttpResponse`. ✓

---

## Check 4 — CPU fallback

`engine.py` lines 33–50:
```python
if torch.cuda.is_available():
    # 4-bit quantised on GPU
else:
    _model = AutoModelForCausalLM.from_pretrained(
        model_name,
        torch_dtype=torch.float32,
        device_map='cpu',
        token=token,
    )
```
No `BitsAndBytesConfig` in the CPU branch; uses `float32`. ✓

---

## Check 5 — HTML partial: Bootstrap Icons + design tokens

`_chatbot.html` uses only `bi-*` icon classes (`bi-chat-dots-fill`, `bi-stars`, `bi-volume-up`, `bi-x-lg`, `bi-mic`, `bi-send-fill`). ✓

`easydoctor.css` chatbot section (lines ~2110+) uses:
- `var(--ed-navy)` for header background and FAB.
- `var(--ed-slate)` for hover/open states.
- `var(--ed-radius-lg)`, `var(--ed-transition)`, and other established tokens.
- No hardcoded colors not already in the design system. ✓

---

## Check 6 — JavaScript ChatWidget methods

| Method | Present | Notes |
|---|---|---|
| `open` | ✓ | unhides panel, sets aria-label |
| `close` | ✓ | hides panel, clears is-open class |
| `sendMessage` | ✓ | CSRF check + delegates to streamResponse |
| `appendUserMessage` | ✓ | creates ed-msg--user bubble |
| `appendBotMessage` | ✓ | creates ed-msg--bot bubble, returns bubble ref |
| `streamResponse` | ✓ | Fetch → ReadableStream → SSE line parsing |
| `startVoiceInput` | ✓ | SpeechRecognition, sets isListening, aria state |
| `stopVoiceInput` | ✓ | stops recognition, clears state |
| `speakText` | ✓ | SpeechSynthesisUtterance, cancels prior speech |
| History cap at 12 | ✓ | `_finishStream` slices to last 12 after each turn; engine also caps server-side |

---

## Check 7 — Widget in base.html on every page

`base.html` line 44: `{% include "partials/_chatbot.html" %}` — unconditional, inside `<body>` before `</body>`. Script loaded with `defer` on line 49. ✓

---

## Check 8 — Existing views, URLs, templates unbroken

- `config/urls.py`: chatbot path appended without touching any existing paths. ✓
- `config/settings.py`: `'chatbot'` appended to end of `INSTALLED_APPS`; no existing app entries changed. ✓
- `base.html`: two new lines added (`{% include %}` and `<script>`); all existing blocks, navbar, footer, messages intact. ✓
- No existing template, view, or URL was modified. ✓

---

## Check 9 — No external AI API calls

Grep for `openai`, `anthropic`, `cohere`, `requests.post`, `urllib` across all chatbot files: **no matches**. Model loaded from HuggingFace Hub (download on first run, then cached locally). `HUGGINGFACE_TOKEN` read from environment, not hardcoded. ✓

---

## Findings

No blockers found. All nine checks pass.
