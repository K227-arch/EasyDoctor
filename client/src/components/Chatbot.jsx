import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';

/*
 * Floating chatbot widget — FAB + slide-up panel.
 * Communicates with POST /chatbot/chat/ (IsAuthenticated on the backend).
 * Requires .ed-chat-* classes from easydoctor.css.
 */

function _formatText(text) {
  // Replace **bold** with <strong>, then split on \n for line breaks.
  const withBold = text.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  return withBold.replace(/\n/g, '<br />');
}

const WELCOME = 'Hi! I am the EasyDoctor assistant. How can I help you today?';
const LOGIN_MSG = 'Please log in to use the assistant.';

export default function Chatbot() {
  const { authenticated } = useAuth();

  const [isOpen, setIsOpen] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(true);

  const messagesRef = useRef(null);
  const recognitionRef = useRef(null);
  const synthKeepAliveRef = useRef(null);
  const hasSpeechRecognition = useRef(
    typeof window !== 'undefined' &&
      !!(window.SpeechRecognition || window.webkitSpeechRecognition),
  );

  // Scroll messages to bottom whenever they change or typing indicator changes.
  useEffect(() => {
    if (messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
  }, [messages, isBusy]);

  // On first open, inject welcome (or login) message.
  useEffect(() => {
    if (!isOpen) return;
    if (messages.length === 0) {
      setMessages([
        { role: 'bot', text: authenticated ? WELCOME : LOGIN_MSG },
      ]);
    }
  }, [isOpen]); // eslint-disable-line react-hooks/exhaustive-deps

  // --- Voice output ---
  const speak = useCallback(
    (text) => {
      if (!voiceEnabled) return;
      if (typeof window === 'undefined' || !window.speechSynthesis) return;
      window.speechSynthesis.cancel();

      const utterance = new SpeechSynthesisUtterance(text);

      utterance.onstart = () => {
        setIsSpeaking(true);
        // Chrome bug: synthesis silently stops after ~15 s without this.
        synthKeepAliveRef.current = setInterval(() => {
          window.speechSynthesis.pause();
          window.speechSynthesis.resume();
        }, 14000);
      };

      utterance.onend = () => {
        setIsSpeaking(false);
        clearInterval(synthKeepAliveRef.current);
      };

      utterance.onerror = () => {
        setIsSpeaking(false);
        clearInterval(synthKeepAliveRef.current);
      };

      window.speechSynthesis.speak(utterance);
    },
    [voiceEnabled],
  );

  // --- Send message ---
  const sendMessage = useCallback(async () => {
    const text = input.trim();
    if (!text || isBusy) return;

    if (!authenticated) {
      setMessages((prev) => [...prev, { role: 'bot', text: LOGIN_MSG }]);
      setInput('');
      return;
    }

    const userMsg = { role: 'user', text };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setIsBusy(true);

    try {
      const data = await api('/chatbot/chat/', { method: 'POST', body: { message: text } });
      const botText = data.answer || '';
      setMessages((prev) => [...prev, { role: 'bot', text: botText }]);
      speak(botText);
    } catch {
      const errText = 'Sorry, I could not reach the server. Please try again.';
      setMessages((prev) => [...prev, { role: 'bot', text: errText }]);
      speak(errText);
    } finally {
      setIsBusy(false);
    }
  }, [input, isBusy, authenticated, speak]);

  // Send on Enter (Shift+Enter = newline).
  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  // --- Voice input ---
  const toggleListening = useCallback(() => {
    if (!hasSpeechRecognition.current) return;

    if (isListening) {
      recognitionRef.current?.stop();
      return;
    }

    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    const recognition = new SR();
    recognition.lang = 'en-US';
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onresult = (e) => {
      const transcript = e.results[0][0].transcript;
      setInput(transcript);
      setIsListening(false);
    };

    recognition.onend = () => setIsListening(false);
    recognition.onerror = () => setIsListening(false);

    recognitionRef.current = recognition;
    setIsListening(true);
    recognition.start();
  }, [isListening]);

  // --- Toggle panel ---
  const toggleOpen = () => setIsOpen((prev) => !prev);
  const closePanel = () => setIsOpen(false);

  const isDisabled = !authenticated;

  return (
    <>
      {/* FAB */}
      <button
        className={`ed-chat-fab${isOpen ? ' is-open' : ''}`}
        onClick={toggleOpen}
        aria-label={isOpen ? 'Close chat' : 'Open chat'}
        type="button"
      >
        <i className={`bi ${isOpen ? 'bi-x-lg' : 'bi-chat-dots-fill'}`} />
      </button>

      {/* Panel */}
      {isOpen && (
        <div className="ed-chat-panel d-flex flex-column">
          {/* Header */}
          <div className="ed-chat-header d-flex align-items-center justify-content-between">
            <span className="fw-semibold">EasyDoctor Assistant</span>
            <div className="d-flex align-items-center gap-2">
              {/* Voice toggle */}
              {typeof window !== 'undefined' && window.speechSynthesis && (
                <button
                  type="button"
                  className={`btn btn-sm btn-link p-0 text-white${isSpeaking ? ' is-speaking' : ''}`}
                  onClick={() => {
                    setVoiceEnabled((v) => !v);
                    if (isSpeaking) {
                      window.speechSynthesis.cancel();
                      setIsSpeaking(false);
                      clearInterval(synthKeepAliveRef.current);
                    }
                  }}
                  aria-label={voiceEnabled ? 'Disable voice' : 'Enable voice'}
                  title={voiceEnabled ? 'Voice on' : 'Voice off'}
                >
                  <i className={`bi ${voiceEnabled ? 'bi-volume-up-fill' : 'bi-volume-mute-fill'}`} />
                </button>
              )}
              <button
                type="button"
                className="btn btn-sm btn-link p-0 text-white"
                onClick={closePanel}
                aria-label="Close chat"
              >
                <i className="bi bi-x-lg" />
              </button>
            </div>
          </div>

          {/* Messages */}
          <div className="ed-chat-messages flex-grow-1" ref={messagesRef}>
            {messages.map((msg, i) =>
              msg.role === 'user' ? (
                <div key={i} className="ed-chat-message is-user">
                  <span>{msg.text}</span>
                </div>
              ) : (
                <div key={i} className="ed-chat-message is-bot">
                  {/* Bot output may contain bold/newlines from the backend. */}
                  <span dangerouslySetInnerHTML={{ __html: _formatText(msg.text) }} />
                </div>
              ),
            )}

            {/* Typing indicator */}
            {isBusy && (
              <div className="ed-chat-typing" aria-live="polite" aria-label="Assistant is typing">
                <span /><span /><span />
              </div>
            )}
          </div>

          {/* Input row */}
          <div className="ed-chat-input-row d-flex align-items-end gap-2">
            <textarea
              className="form-control form-control-sm flex-grow-1"
              rows={1}
              placeholder={isDisabled ? 'Log in to chat…' : 'Ask a question…'}
              value={input}
              disabled={isDisabled || isBusy}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              aria-label="Chat message"
            />

            {hasSpeechRecognition.current && (
              <button
                type="button"
                className={`btn btn-sm btn-outline-secondary${isListening ? ' is-listening' : ''}`}
                onClick={toggleListening}
                disabled={isDisabled || isBusy}
                aria-label={isListening ? 'Stop listening' : 'Start voice input'}
                title="Voice input"
              >
                <i className={`bi ${isListening ? 'bi-stop-circle-fill' : 'bi-mic-fill'}`} />
              </button>
            )}

            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={sendMessage}
              disabled={isDisabled || isBusy || !input.trim()}
              aria-label="Send message"
            >
              <i className="bi bi-send-fill" />
            </button>
          </div>
        </div>
      )}
    </>
  );
}
