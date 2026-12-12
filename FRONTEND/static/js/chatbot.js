/**
 * EasyDoctor offline chatbot widget
 * Handles: open/close, text send, SSE streaming, STT (Web Speech API), TTS (SpeechSynthesis)
 */
(function () {
    'use strict';

    // ---- Utilities --------------------------------------------------------

    function getCsrfToken() {
        var match = document.cookie.match(/csrftoken=([^;]+)/);
        return match ? match[1] : '';
    }

    // ---- ChatWidget class -------------------------------------------------

    function ChatWidget() {
        this.isOpen = false;
        this.isStreaming = false;
        this.history = [];          // [{role, content}, ...] last 12 items
        this.voiceEnabled = localStorage.getItem('ed-chat-voice') !== 'false';
        this.recognition = null;
        this.isListening = false;
        this.speechSupported = !!(
            (window.SpeechRecognition || window.webkitSpeechRecognition) &&
            window.speechSynthesis
        );

        // DOM references
        this.fab      = document.getElementById('ed-chat-fab');
        this.panel    = document.getElementById('ed-chat-panel');
        this.messages = document.getElementById('ed-chat-messages');
        this.input    = document.getElementById('ed-chat-input');
        this.sendBtn  = document.getElementById('ed-chat-send');
        this.micBtn   = document.getElementById('ed-chat-mic');
        this.closeBtn = document.getElementById('ed-chat-close');
        this.voiceBtn = document.getElementById('ed-chat-voice-toggle');

        if (!this.fab || !this.panel) return; // widget not in DOM

        this._bindEvents();
        this._applyVoiceToggleUI();

        // Hide mic if Web Speech API is unavailable
        if (!this.speechSupported && this.micBtn) {
            this.micBtn.style.display = 'none';
        }
        if (!this.speechSupported && this.voiceBtn) {
            this.voiceBtn.style.display = 'none';
        }
    }

    ChatWidget.prototype._bindEvents = function () {
        var self = this;

        this.fab.addEventListener('click', function () {
            self.isOpen ? self.close() : self.open();
        });

        this.closeBtn.addEventListener('click', function () {
            self.close();
        });

        this.sendBtn.addEventListener('click', function () {
            self._onSend();
        });

        this.input.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                self._onSend();
            }
        });

        this.micBtn && this.micBtn.addEventListener('click', function () {
            self.isListening ? self.stopVoiceInput() : self.startVoiceInput();
        });

        this.voiceBtn && this.voiceBtn.addEventListener('click', function () {
            self.voiceEnabled = !self.voiceEnabled;
            localStorage.setItem('ed-chat-voice', self.voiceEnabled ? 'true' : 'false');
            self._applyVoiceToggleUI();
        });
    };

    ChatWidget.prototype._applyVoiceToggleUI = function () {
        if (!this.voiceBtn) return;
        this.voiceBtn.setAttribute('aria-pressed', this.voiceEnabled ? 'true' : 'false');
        this.voiceBtn.title = this.voiceEnabled ? 'Voice output on' : 'Voice output off';
    };

    ChatWidget.prototype.open = function () {
        this.isOpen = true;
        this.panel.hidden = false;
        this.fab.classList.add('is-open');
        this.fab.setAttribute('aria-label', 'Close EasyDoctor Assistant');
        this.input.focus();
    };

    ChatWidget.prototype.close = function () {
        this.isOpen = false;
        this.panel.hidden = true;
        this.fab.classList.remove('is-open');
        this.fab.setAttribute('aria-label', 'Open EasyDoctor Assistant');
    };

    ChatWidget.prototype._onSend = function () {
        if (this.isStreaming) return;
        var text = this.input.value.trim();
        if (!text) return;
        this.input.value = '';
        this.sendMessage(text);
    };

    ChatWidget.prototype.sendMessage = function (text) {
        // Check login: CSRF cookie missing means user is not authenticated.
        // The backend also enforces @login_required; this is a UX hint only.
        if (!getCsrfToken()) {
            this.appendUserMessage(text);
            var bubble = this.appendBotMessage();
            bubble.textContent = 'Please log in to use the assistant.';
            return;
        }

        this.appendUserMessage(text);
        this.streamResponse(text);
    };

    ChatWidget.prototype.appendUserMessage = function (text) {
        var div = document.createElement('div');
        div.className = 'ed-msg ed-msg--user';
        var bubble = document.createElement('div');
        bubble.className = 'ed-msg-bubble';
        bubble.textContent = text;
        div.appendChild(bubble);
        this.messages.appendChild(div);
        this._scrollToBottom();
    };

    ChatWidget.prototype.appendBotMessage = function () {
        var div = document.createElement('div');
        div.className = 'ed-msg ed-msg--bot';
        var bubble = document.createElement('div');
        bubble.className = 'ed-msg-bubble';
        div.appendChild(bubble);
        this.messages.appendChild(div);
        this._scrollToBottom();
        return bubble;
    };

    ChatWidget.prototype._showTyping = function () {
        var div = document.createElement('div');
        div.className = 'ed-msg ed-msg--bot';
        div.id = 'ed-chat-typing';
        div.innerHTML = '<div class="ed-msg-bubble"><div class="ed-typing"><span></span><span></span><span></span></div></div>';
        this.messages.appendChild(div);
        this._scrollToBottom();
    };

    ChatWidget.prototype._hideTyping = function () {
        var el = document.getElementById('ed-chat-typing');
        if (el) el.remove();
    };

    ChatWidget.prototype._scrollToBottom = function () {
        this.messages.scrollTop = this.messages.scrollHeight;
    };

    ChatWidget.prototype.streamResponse = function (message) {
        var self = this;
        this.isStreaming = true;
        this.sendBtn.disabled = true;
        this._showTyping();

        var historySnapshot = this.history.slice(); // copy before async

        fetch('/chatbot/chat/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify({ message: message, history: historySnapshot }),
        })
        .then(function (response) {
            if (!response.ok) {
                throw new Error('HTTP ' + response.status);
            }
            self._hideTyping();
            var bubble = self.appendBotMessage();
            var fullText = '';
            var reader = response.body.getReader();
            var decoder = new TextDecoder();
            var buffer = '';

            function readChunk() {
                return reader.read().then(function (result) {
                    if (result.done) {
                        self._finishStream(message, fullText);
                        return;
                    }
                    buffer += decoder.decode(result.value, { stream: true });
                    var lines = buffer.split('\n');
                    buffer = lines.pop(); // last item may be incomplete
                    lines.forEach(function (line) {
                        if (!line.startsWith('data: ')) return;
                        var payload = line.slice(6);
                        if (payload === '[DONE]') return;
                        if (payload.startsWith('[ERROR]')) {
                            bubble.textContent = 'Sorry, the assistant is unavailable right now.';
                            return;
                        }
                        // Unescape newlines
                        var token = payload.replace(/\\n/g, '\n');
                        fullText += token;
                        bubble.textContent = fullText;
                        self._scrollToBottom();
                    });
                    return readChunk();
                });
            }
            return readChunk();
        })
        .catch(function (err) {
            self._hideTyping();
            var bubble = self.appendBotMessage();
            bubble.textContent = 'Sorry, the assistant is unavailable right now.';
            console.warn('[chatbot] fetch error:', err);
            self._finishStream(message, '');
        });
    };

    ChatWidget.prototype._finishStream = function (userMessage, botText) {
        this.isStreaming = false;
        this.sendBtn.disabled = false;

        // Update history
        if (userMessage && botText) {
            this.history.push({ role: 'user', content: userMessage });
            this.history.push({ role: 'assistant', content: botText });
            // Keep last 12 messages (6 exchanges)
            if (this.history.length > 12) {
                this.history = this.history.slice(this.history.length - 12);
            }
        }

        // TTS
        if (botText && this.voiceEnabled && this.speechSupported) {
            this.speakText(botText);
        }
    };

    // ---- Voice input (STT) -----------------------------------------------

    ChatWidget.prototype.startVoiceInput = function () {
        if (!this.speechSupported) return;
        var self = this;
        var SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        this.recognition = new SpeechRecognition();
        this.recognition.lang = 'en-US';
        this.recognition.interimResults = false;
        this.recognition.maxAlternatives = 1;

        this.recognition.onresult = function (event) {
            var transcript = event.results[0][0].transcript;
            self.input.value = transcript;
            self.stopVoiceInput();
            // Auto-send after a short delay
            setTimeout(function () { self._onSend(); }, 300);
        };

        this.recognition.onerror = function (event) {
            console.warn('[chatbot] Speech recognition error:', event.error);
            self.stopVoiceInput();
        };

        this.recognition.onend = function () {
            if (self.isListening) self.stopVoiceInput();
        };

        this.recognition.start();
        this.isListening = true;
        this.micBtn && this.micBtn.setAttribute('aria-pressed', 'true');
        this.micBtn && this.micBtn.setAttribute('aria-label', 'Stop voice input');
    };

    ChatWidget.prototype.stopVoiceInput = function () {
        if (this.recognition) {
            try { this.recognition.stop(); } catch (e) { /* already stopped */ }
            this.recognition = null;
        }
        this.isListening = false;
        this.micBtn && this.micBtn.setAttribute('aria-pressed', 'false');
        this.micBtn && this.micBtn.setAttribute('aria-label', 'Start voice input');
    };

    // ---- Voice output (TTS) ----------------------------------------------

    ChatWidget.prototype.speakText = function (text) {
        if (!window.speechSynthesis) return;
        // Cancel any ongoing speech
        window.speechSynthesis.cancel();
        var utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = 'en-US';
        utterance.rate = 1.0;
        utterance.pitch = 1.0;
        window.speechSynthesis.speak(utterance);
    };

    // ---- Boot ------------------------------------------------------------

    document.addEventListener('DOMContentLoaded', function () {
        window.edChatWidget = new ChatWidget();
    });

})();
