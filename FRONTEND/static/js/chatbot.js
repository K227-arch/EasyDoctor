/**
 * EasyDoctor navigation assistant widget
 * Text + voice input (Web Speech API STT), voice output (SpeechSynthesis TTS)
 * Communicates with /chatbot/chat/ — returns JSON instantly, no streaming.
 */
(function () {
    'use strict';

    // ---- Utilities --------------------------------------------------------

    function getCsrfToken() {
        // Prefer the meta tag set by Django (always present, even on pages without forms)
        var meta = document.querySelector('meta[name="csrf-token"]');
        if (meta) return meta.getAttribute('content');
        // Fallback: read from cookie
        var match = document.cookie.match(/csrftoken=([^;]+)/);
        return match ? match[1] : '';
    }

    // ---- ChatWidget -------------------------------------------------------

    function ChatWidget() {
        this.isOpen = false;
        this.isBusy = false;
        this.voiceEnabled = localStorage.getItem('ed-chat-voice') !== 'false';
        this.recognition = null;
        this.isListening = false;
        this.speechSupported = !!(
            (window.SpeechRecognition || window.webkitSpeechRecognition) &&
            window.speechSynthesis
        );

        this.fab      = document.getElementById('ed-chat-fab');
        this.panel    = document.getElementById('ed-chat-panel');
        this.messages = document.getElementById('ed-chat-messages');
        this.input    = document.getElementById('ed-chat-input');
        this.sendBtn  = document.getElementById('ed-chat-send');
        this.micBtn   = document.getElementById('ed-chat-mic');
        this.closeBtn = document.getElementById('ed-chat-close');
        this.voiceBtn = document.getElementById('ed-chat-voice-toggle');

        if (!this.fab || !this.panel) return;

        this._bindEvents();
        this._applyVoiceToggleUI();

        if (!this.speechSupported) {
            if (this.micBtn)   this.micBtn.style.display = 'none';
            if (this.voiceBtn) this.voiceBtn.style.display = 'none';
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

        if (this.micBtn) {
            this.micBtn.addEventListener('click', function () {
                self.isListening ? self.stopVoiceInput() : self.startVoiceInput();
            });
        }

        if (this.voiceBtn) {
            this.voiceBtn.addEventListener('click', function () {
                self.voiceEnabled = !self.voiceEnabled;
                localStorage.setItem('ed-chat-voice', self.voiceEnabled ? 'true' : 'false');
                self._applyVoiceToggleUI();
            });
        }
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
        if (this.isBusy) return;
        var text = this.input.value.trim();
        if (!text) return;
        this.input.value = '';
        this.sendMessage(text);
    };

    ChatWidget.prototype.sendMessage = function (text) {
        this._appendUserMessage(text);
        this._fetchAnswer(text);
    };

    ChatWidget.prototype._appendUserMessage = function (text) {
        var div = document.createElement('div');
        div.className = 'ed-msg ed-msg--user';
        var bubble = document.createElement('div');
        bubble.className = 'ed-msg-bubble';
        bubble.textContent = text;
        div.appendChild(bubble);
        this.messages.appendChild(div);
        this._scrollToBottom();
    };

    ChatWidget.prototype._appendBotMessage = function (text) {
        var div = document.createElement('div');
        div.className = 'ed-msg ed-msg--bot';
        var bubble = document.createElement('div');
        bubble.className = 'ed-msg-bubble';
        // Render **bold** markdown and newlines
        bubble.innerHTML = this._formatText(text);
        div.appendChild(bubble);
        this.messages.appendChild(div);
        this._scrollToBottom();

        if (this.voiceEnabled && this.speechSupported) {
            this.speakText(text.replace(/\*\*/g, ''));
        }
    };

    ChatWidget.prototype._formatText = function (text) {
        // Convert **bold** to <strong> and \n to <br>
        return text
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
            .replace(/\n/g, '<br>');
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

    ChatWidget.prototype._fetchAnswer = function (message) {
        var self = this;
        this.isBusy = true;
        this.sendBtn.disabled = true;
        this._showTyping();

        fetch('/chatbot/chat/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify({ message: message }),
        })
        .then(function (response) {
            // If redirected to login page, response is HTML not JSON
            var contentType = response.headers.get('content-type') || '';
            if (!contentType.includes('application/json')) {
                throw new Error('not-json:' + response.status);
            }
            return response.json();
        })
        .then(function (data) {
            self._hideTyping();
            if (data.error) {
                self._appendBotMessage('Sorry, something went wrong: ' + data.error);
            } else {
                var answer = data.answer || 'I could not find an answer. Try asking about booking, profile, or notifications.';
                self._appendBotMessage(answer);
            }
        })
        .catch(function (err) {
            self._hideTyping();
            var msg = 'Could not reach the assistant.';
            if (err.message && err.message.startsWith('not-json:302')) {
                msg = 'Please log in to use the assistant.';
            } else if (err.message && err.message.startsWith('not-json:')) {
                msg = 'The assistant returned an unexpected response. Please try again.';
            }
            self._appendBotMessage(msg);
            console.warn('[chatbot] error:', err);
        })
        .then(function () {
            // Always re-enable regardless of success or failure
            self.isBusy = false;
            self.sendBtn.disabled = false;
        });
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
        if (this.micBtn) {
            this.micBtn.setAttribute('aria-pressed', 'true');
            this.micBtn.setAttribute('aria-label', 'Stop voice input');
            this.micBtn.classList.add('is-listening');
        }
    };

    ChatWidget.prototype.stopVoiceInput = function () {
        if (this.recognition) {
            try { this.recognition.stop(); } catch (e) { /* already stopped */ }
            this.recognition = null;
        }
        this.isListening = false;
        if (this.micBtn) {
            this.micBtn.setAttribute('aria-pressed', 'false');
            this.micBtn.setAttribute('aria-label', 'Start voice input');
            this.micBtn.classList.remove('is-listening');
        }
    };

    ChatWidget.prototype.speakText = function (text) {
        if (!window.speechSynthesis) return;

        // Cancel any ongoing speech first
        window.speechSynthesis.cancel();

        var self = this;
        var utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = 'en-US';
        utterance.rate = 1.0;

        // Visual: mark voice button as "speaking"
        if (this.voiceBtn) {
            this.voiceBtn.classList.add('is-speaking');
            this.voiceBtn.title = 'Speaking… (click to stop)';
        }

        // Allow clicking the voice toggle to stop speaking mid-sentence
        var stopOnClick = function () {
            window.speechSynthesis.cancel();
        };
        if (this.voiceBtn) {
            this.voiceBtn.addEventListener('click', stopOnClick, { once: true });
        }

        // Chrome/Edge bug: speechSynthesis pauses itself after ~15 seconds.
        // Keep it alive by calling resume() every 10 seconds while speaking.
        var keepAlive = setInterval(function () {
            if (window.speechSynthesis.paused) {
                window.speechSynthesis.resume();
            }
            if (!window.speechSynthesis.speaking) {
                clearInterval(keepAlive);
            }
        }, 10000);

        var cleanup = function () {
            clearInterval(keepAlive);
            if (self.voiceBtn) {
                self.voiceBtn.classList.remove('is-speaking');
                self.voiceBtn.title = self.voiceEnabled ? 'Voice output on' : 'Voice output off';
                self.voiceBtn.removeEventListener('click', stopOnClick);
            }
        };

        utterance.onend = cleanup;
        utterance.onerror = cleanup;

        window.speechSynthesis.speak(utterance);
    };

    // ---- Boot ------------------------------------------------------------

    document.addEventListener('DOMContentLoaded', function () {
        window.edChatWidget = new ChatWidget();
    });

})();
