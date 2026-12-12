import logging
import os
import threading
from typing import Generator

logger = logging.getLogger(__name__)

_model = None
_tokenizer = None
_load_attempted = False
_load_failed = False
_lock = threading.Lock()


def _load_model():
    global _model, _tokenizer, _load_attempted, _load_failed
    with _lock:
        if _load_attempted:
            return
        _load_attempted = True
    try:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

        token = os.environ.get('HUGGINGFACE_TOKEN', '')
        model_name = 'microsoft/Phi-3-mini-4k-instruct'
        logger.info('Loading Phi-3-mini-4k-instruct (first use)...')

        _tokenizer = AutoTokenizer.from_pretrained(model_name, token=token)

        if torch.cuda.is_available():
            bnb_config = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=torch.float16,
            )
            _model = AutoModelForCausalLM.from_pretrained(
                model_name,
                quantization_config=bnb_config,
                device_map='auto',
                token=token,
            )
            logger.info('Phi-3-mini-4k-instruct loaded with 4-bit quantisation on CUDA.')
        else:
            _model = AutoModelForCausalLM.from_pretrained(
                model_name,
                torch_dtype=torch.float32,
                device_map='cpu',
                token=token,
            )
            logger.info('Phi-3-mini-4k-instruct loaded on CPU in float32 (no CUDA).')
    except Exception as exc:
        _load_failed = True
        logger.warning('Phi-3-mini-4k-instruct failed to load: %s', exc)


def generate_response(message: str, history: list) -> Generator[str, None, None]:
    """Yield token strings one at a time for the given message and history."""
    _load_model()
    if _load_failed or _model is None or _tokenizer is None:
        yield 'Sorry, the AI assistant is currently unavailable. Please try again later.'
        return

    try:
        import threading
        import torch
        from transformers import TextIteratorStreamer
        from chatbot.system_prompt import SYSTEM_PROMPT

        # Cap history at last 6 exchanges (12 messages).
        trimmed_history = history[-12:] if len(history) > 12 else history

        messages = [{'role': 'system', 'content': SYSTEM_PROMPT}]
        messages.extend(trimmed_history)
        messages.append({'role': 'user', 'content': message})

        prompt = _tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = _tokenizer(prompt, return_tensors='pt')
        device = next(_model.parameters()).device
        inputs = {k: v.to(device) for k, v in inputs.items()}

        streamer = TextIteratorStreamer(
            _tokenizer, skip_prompt=True, skip_special_tokens=True
        )
        generation_kwargs = dict(
            **inputs,
            streamer=streamer,
            max_new_tokens=512,
            do_sample=True,
            temperature=0.7,
            top_p=0.9,
        )

        # Run generation in a background thread so we can iterate the streamer.
        thread = threading.Thread(target=_model.generate, kwargs=generation_kwargs)
        thread.start()

        for token_text in streamer:
            yield token_text

        thread.join()
    except Exception as exc:
        logger.warning('Chatbot generation failed: %s', exc)
        yield '\nSorry, an error occurred while generating a response.'
