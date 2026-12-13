import logging
import os

logger = logging.getLogger(__name__)

# Sunbird NLLB model — Ugandan languages
LANGUAGE_TOKENS = {
    'eng': 256047,
    'ach': 256111,
    'lgg': 256008,
    'lug': 256110,
    'nyn': 256002,
    'teo': 256006,
}

# Swahili uses a separate Helsinki-NLP model (Sunbird does not support swa)
SWAHILI_MODEL_NAME = 'Helsinki-NLP/opus-mt-en-sw'

_tokenizer = None
_model = None
_load_attempted = False
_load_failed = False

_swa_tokenizer = None
_swa_model = None
_swa_load_attempted = False
_swa_load_failed = False


def _load_model():
    global _tokenizer, _model, _load_attempted, _load_failed
    if _load_attempted:
        return
    _load_attempted = True
    try:
        from transformers import M2M100ForConditionalGeneration, NllbTokenizer
        import torch
        token = os.environ.get('HUGGINGFACE_TOKEN', '')
        model_name = 'Sunbird/translate-nllb-1.3b-salt'
        logger.info('Loading Sunbird translation model...')
        _tokenizer = NllbTokenizer.from_pretrained(model_name, token=token)
        _model = M2M100ForConditionalGeneration.from_pretrained(model_name, token=token)
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        _model = _model.to(device)
        logger.info('Sunbird model loaded on %s.', device)
    except Exception as exc:
        _load_failed = True
        logger.warning('Sunbird model failed to load: %s', exc)


def _load_swa_model():
    global _swa_tokenizer, _swa_model, _swa_load_attempted, _swa_load_failed
    if _swa_load_attempted:
        return
    _swa_load_attempted = True
    try:
        from transformers import MarianMTModel, MarianTokenizer
        import torch
        token = os.environ.get('HUGGINGFACE_TOKEN', '')
        logger.info('Loading Helsinki-NLP Swahili model...')
        _swa_tokenizer = MarianTokenizer.from_pretrained(SWAHILI_MODEL_NAME, token=token)
        _swa_model = MarianMTModel.from_pretrained(SWAHILI_MODEL_NAME, token=token)
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        _swa_model = _swa_model.to(device)
        logger.info('Swahili model loaded on %s.', device)
    except Exception as exc:
        _swa_load_failed = True
        logger.warning('Swahili model failed to load: %s', exc)


def _translate_swa(text: str) -> str:
    """Translate English to Swahili using Helsinki-NLP/opus-mt-en-sw."""
    _load_swa_model()
    if _swa_load_failed or _swa_model is None or _swa_tokenizer is None:
        return text
    try:
        import torch
        device = next(_swa_model.parameters()).device
        inputs = _swa_tokenizer([text], return_tensors='pt', padding=True).to(device)
        translated = _swa_model.generate(**inputs, max_length=100, num_beams=5)
        result = _swa_tokenizer.batch_decode(translated, skip_special_tokens=True)[0]
        return result
    except Exception as exc:
        logger.warning('Swahili translation failed: %s', exc)
        return text


def translate(text: str, target_lang: str) -> str:
    """Translate *text* from English to *target_lang*. Returns original on failure."""
    if not text or target_lang == 'eng':
        return text

    # Check DB cache first
    try:
        from .models import TranslationCache
        cached = TranslationCache.objects.filter(
            source_text=text, target_language=target_lang
        ).first()
        if cached is not None:
            return cached.translated_text
    except Exception as exc:
        logger.warning('TranslationCache lookup failed: %s', exc)

    # Route Swahili to Helsinki model
    if target_lang == 'swa':
        result = _translate_swa(text)
    elif target_lang not in LANGUAGE_TOKENS:
        return text
    else:
        # Sunbird NLLB model for Ugandan languages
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
            logger.warning('Translation failed lang=%s: %s', target_lang, exc)
            return text

    # Store in cache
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
