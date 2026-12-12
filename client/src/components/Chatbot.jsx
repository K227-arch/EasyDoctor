import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api/client.js';

/*
 * Floating chatbot widget — FAB + slide-up panel.
 * Works for everyone, logged in or not — the backend endpoint is public.
 * Requires .ed-chat-* classes from easydoctor.css.
 */

function _formatText(text) {
  const withBold = text.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  return withBold.replace(/\n/g, '<br />');
}

const WELCOME =
  "Hi! I'm the EasyDoctor assistant. Ask me anything about navigating the app — try:\n" +
  '• "How do I book an appointment?"\n' +
  '• "Where is my profile?"\n' +
  '• "How do I change my language?"\n' +
  '• "How do I add time slots?"';

export default function Chatbot() {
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

  // Scroll to bottom on new messages or typing indicator.
  useEffect(() => {
    if (messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
  }, [messages, isBusy]);

  // Show welcome on first open.
  useEffect(() => {
    if (!isOpen) return;
    if (messages.length === 0) {
      setMessages([{ role: 'bot', text: WELCOME }]);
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

    setMessages((prev) => [...prev, { role: 'user', text }]);
    setInput('');
    setIsBusy(true);

    try {
      const data = await api('/api/chat/', { method: 'POST', body: { message: text } });
      const botText = data.answer || "I didn't quite get that. Try asking about booking, profile, or notifications.";
      setMessages((prev) => [...prev, { role: 'bot', text: botText }]);
      speak(botText);
    } catch {
      const errText = 'Sorry, I could not reach the server. Please try again.';
      setMessages((prev) => [...prev, { role: 'bot', text: errText }]);
    } finally {
      setIsBusy(false);
    }
  }, [input, isBusy, speak]);

  // Send on Enter (Shift+Enter keeps newline).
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

  const toggleOpen = () => setIsOpen((prev) => !prev);
  const closePanel = () => setIsOpen(false);

  return (
    <>
      {/* FAB */}
      <button
        className={`ed-chat-fab${isOpen ? ' is-open' : ''}`}
        onClick={toggleOpen}
        aria-label={isOpen ? 'Close chat' : 'Open EasyDoctor Assistant'}
        type="button"
      >
        <i className={`bi ${isOpen ? 'bi-x-lg' : 'bi-chat-dots-fill'}`} />
      </button>

      {/* Panel */}
      {isOpen && (
        <div className="ed-chat-panel d-flex flex-column">
          {/* Header */}
          <div className="ed-chat-header d-flex align-items-center justify-content-between">
            <div className="d-flex align-items-center gap-2">
              <i className="bi bi-stars" aria-hidden="true" />
              <span className="fw-semibold">EasyDoctor Assistant</span>
              <span className="ed-chat-badge">Navigation Help</span>
            </div>
            <div className="d-flex align-items-center gap-2">
              {typeof window !== 'undefined' && window.speechSynthesis && (
                <button
                  type="button"
                  className={`ed-chat-icon-btn${isSpeaking ? ' is-speaking' : ''}`}
                  onClick={() => {
                    setVoiceEnabled((v) => !v);
                    if (isSpeaking) {
                      window.speechSynthesis.cancel();
                      setIsSpeaking(false);
                      clearInterval(synthKeepAliveRef.current);
                    }
                  }}
                  aria-label={voiceEnabled ? 'Voice output on' : 'Voice output off'}
                  aria-pressed={voiceEnabled}
                  title={voiceEnabled ? 'Voice output on' : 'Voice output off'}
                >
                  <i className={`bi ${voiceEnabled ? 'bi-volume-up' : 'bi-volume-mute'}`} />
                </button>
              )}
              <button
                type="button"
                className="ed-chat-icon-btn"
                onClick={closePanel}
                aria-label="Close assistant"
              >
                <i className="bi bi-x-lg" />
              </button>
            </div>
          </div>

          {/* Messages */}
          <div id="ed-chat-messages" className="ed-chat-messages" role="log" aria-live="polite" ref={messagesRef}>
            {messages.map((msg, i) =>
              msg.role === 'user' ? (
                <div key={i} className="ed-msg ed-msg--user">
                  <div className="ed-msg-bubble">{msg.text}</div>
                </div>
              ) : (
                <div key={i} className="ed-msg ed-msg--bot">
                  <div
                    className="ed-msg-bubble"
                    dangerouslySetInnerHTML={{ __html: _formatText(msg.text) }}
                  />
                </div>
              ),
            )}
            {isBusy && (
              <div className="ed-msg ed-msg--bot">
                <div className="ed-msg-bubble">
                  <div className="ed-typing"><span /><span /><span /></div>
                </div>
              </div>
            )}
          </div>

          {/* Input row */}
          <div className="ed-chat-footer">
            <input
              id="ed-chat-input"
              className="ed-chat-input"
              type="text"
              placeholder="Ask a question…"
              value={input}
              disabled={isBusy}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              aria-label="Your message"
              maxLength={500}
              autoComplete="off"
            />
            {hasSpeechRecognition.current && (
              <button
                type="button"
                className={`ed-chat-icon-btn${isListening ? ' is-listening' : ''}`}
                onClick={toggleListening}
                disabled={isBusy}
                aria-label={isListening ? 'Stop voice input' : 'Start voice input'}
                aria-pressed={isListening}
                title="Voice input"
              >
                <i className="bi bi-mic" />
              </button>
            )}
            <button
              type="button"
              className="ed-chat-send-btn"
              onClick={sendMessage}
              disabled={isBusy || !input.trim()}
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
