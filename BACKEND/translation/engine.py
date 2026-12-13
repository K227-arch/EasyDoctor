import logging
import os

logger = logging.getLogger(__name__)

LANGUAGE_TOKENS = {
    'eng': 256047,
    'ach': 256111,
    'lgg': 256008,
    'lug': 256110,
    'nyn': 256002,
    'teo': 256006,
}

_tokenizer = None
_model = None
_load_attempted = False
_load_failed = False


def _load_model():
    global _tokenizer, _model, _load_attempted, _load_failed
    if _load_attempted:
        return
    _load_attempted = True
    try:
        from transformers import M2M100ForConditionalGeneration, NllbTokenizer
    except ImportError:
        _load_failed = True
        logger.info('transformers not installed — translation model unavailable, DB cache only.')
        return
    try:
        import torch
        token = os.environ.get('HUGGINGFACE_TOKEN', '')
        model_name = 'Sunbird/translate-nllb-1.3b-salt'
        logger.info('Loading Sunbird translation model (first use)...')
        _tokenizer = NllbTokenizer.from_pretrained(model_name, token=token)
        _model = M2M100ForConditionalGeneration.from_pretrained(model_name, token=token)
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        _model = _model.to(device)
        logger.info('Sunbird translation model loaded on %s.', device)
    except Exception as exc:
        _load_failed = True
        logger.warning('Sunbird translation model failed to load: %s. Translations will fall back to English.', exc)


def translate(text: str, target_lang: str) -> str:
    """Translate *text* from English to *target_lang*. Returns original text on any failure."""
    if not text or target_lang == 'eng':
        return text

    # Check cache first (avoids loading the model for already-seen strings).
    try:
        from .models import TranslationCache
        cached = TranslationCache.objects.filter(
            source_text=text, target_language=target_lang
        ).first()
        if cached is not None:
            return cached.translated_text
    except Exception as exc:
        logger.warning('TranslationCache lookup failed: %s', exc)

    # Lazy-load model.
    _load_model()
    if _load_failed or _model is None or _tokenizer is None:
        return text

    try:
        import torch
        device = next(_model.parameters()).device
        inputs = _tokenizer(text, return_tensors='pt').to(device)
        inputs['input_ids'][0][0] = LANGUAGE_TOKENS['eng']
        translated_tokens = _model.generate(
            **inputs,
            forced_bos_token_id=LANGUAGE_TOKENS[target_lang],
            max_length=100,
            num_beams=5,
        )
        result = _tokenizer.batch_decode(translated_tokens, skip_special_tokens=True)[0]
    except Exception as exc:
        logger.warning('Translation call failed for lang=%s: %s. Returning original text.', target_lang, exc)
        return text

    # Store in cache.
    try:
        from .models import TranslationCache
        TranslationCache.objects.get_or_create(
            source_text=text,
            target_language=target_lang,
            defaults={'translated_text': result},
        )
    except Exception as exc:
        logger.warning('TranslationCache save failed: %s', exc)

    return result
