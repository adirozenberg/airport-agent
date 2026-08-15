import { useState, useRef, useEffect, useCallback, memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./App.css";

const API_URL = "http://localhost:8000/chat";

const SAMPLE_QUESTIONS = [
  "What percentage of flights out of Anchorage are long-haul?",
  "Compare LA and Santa Ana airport congestion levels.",
  "Which airports in Massachusetts are strong candidates for terminal expansion?",
  "What are SFO's key metrics and is there unmet demand?",
];

function MicIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
      <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
      <line x1="12" y1="19" x2="12" y2="23" />
      <line x1="8" y1="23" x2="16" y2="23" />
    </svg>
  );
}

function SpeakerIcon({ active }) {
  return (
    <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polygon points="3 9 8 9 13 4 13 20 8 15 3 15 3 9" />
      {active && <path d="M16.5 8.5a5 5 0 0 1 0 7" />}
    </svg>
  );
}

function BackIcon() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor"
      strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M19 12H5" />
      <path d="M12 19l-7-7 7-7" />
    </svg>
  );
}

// Strips Markdown down to plain, speakable text — reading "**53,875**" or a
// raw table row aloud verbatim sounds bad, so formatting marks are removed
// and structural characters (pipes, rules) become pauses instead of symbols.
function stripMarkdownForSpeech(markdown) {
  return markdown
    .replace(/```[\s\S]*?```/g, "")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+\.\s+/gm, "")
    .replace(/^\|?[\s:-]*-{2,}[\s:|-]*\|?\s*$/gm, "")
    .replace(/\|/g, ", ")
    .replace(/\n{2,}/g, ". ")
    .replace(/\n/g, " ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

// Reads an assistant answer aloud via the browser's built-in text-to-speech.
// Broader support than SpeechRecognition (works in Firefox/Safari too), and
// has none of its flaky-continuous-mode issues — speak()/cancel() is simple.
function useVoiceOutput() {
  const [speakingIndex, setSpeakingIndex] = useState(null);
  const supported = typeof window !== "undefined" && "speechSynthesis" in window;

  const stop = useCallback(() => {
    if (supported) window.speechSynthesis.cancel();
    setSpeakingIndex(null);
  }, [supported]);

  useEffect(() => () => stop(), [stop]);

  // useCallback keeps this reference stable across renders not caused by
  // speakingIndex changing, so Bubble's React.memo below can actually skip
  // re-rendering (and re-parsing Markdown for) unrelated messages.
  const toggle = useCallback((index, markdownText) => {
    if (!supported) return;
    window.speechSynthesis.cancel();
    if (speakingIndex === index) {
      setSpeakingIndex(null);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(stripMarkdownForSpeech(markdownText));
    utterance.onend = () => setSpeakingIndex(null);
    utterance.onerror = () => setSpeakingIndex(null);
    window.speechSynthesis.speak(utterance);
    setSpeakingIndex(index);
  }, [supported, speakingIndex]);

  return { speakingIndex, toggle, stop, supported };
}

// Wraps the browser's native speech-to-text so a question can be asked by
// voice instead of typed. Chrome/Edge only (no webkitSpeechRecognition in
// Firefox/Safari) — callers check `supported` and hide the mic entirely
// when it's false, rather than showing a button that silently fails.
//
// How long to wait after the last detected speech activity before treating
// the question as finished and auto-sending. Long enough to tolerate a
// natural mid-sentence breath, short enough not to feel unresponsive.
const VOICE_SILENCE_MS = 2500;
// Chrome's continuous=true is unreliable in practice — it sometimes ends a
// session on its own after a few seconds with no error at all, even while
// speech is ongoing. Auto-restarting on an unexpected end works around it,
// but is capped so a real problem (blocked mic, no network) fails loudly
// instead of spinning forever.
const MAX_AUTO_RESTARTS = 4;

function useVoiceInput(onResult) {
  const recognitionRef = useRef(null);
  const transcriptRef = useRef("");
  const silenceTimerRef = useRef(null);
  const endingRef = useRef(false); // true once WE decided the turn is over
  const restartsSinceResultRef = useRef(0);
  const [listening, setListening] = useState(false);
  const SpeechRecognitionImpl =
    typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);

  function clearSilenceTimer() {
    clearTimeout(silenceTimerRef.current);
  }

  function armSilenceTimer() {
    clearSilenceTimer();
    silenceTimerRef.current = setTimeout(() => {
      endingRef.current = true;
      recognitionRef.current?.stop();
    }, VOICE_SILENCE_MS);
  }

  function startSession() {
    const recognition = new SpeechRecognitionImpl();
    recognition.lang = "en-US";
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    // Flip to "listening" only once the browser confirms the mic is
    // actually capturing (onstart), not the instant start() is called —
    // there's a real startup lag, and marking it ready too early meant
    // people spoke before the mic was hot, clipping the first word or two.
    recognition.onstart = () => {
      setListening(true);
      armSilenceTimer();
    };
    recognition.onresult = (e) => {
      armSilenceTimer(); // any speech activity pushes the deadline back out
      restartsSinceResultRef.current = 0;
      let finalText = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
      }
      if (finalText) transcriptRef.current += finalText + " ";
    };
    recognition.onerror = (e) => {
      console.error("Speech recognition error:", e.error, e.message);
      // "no-speech" fires routinely and is handled by the restart-on-end
      // path below; anything else means give up rather than keep retrying.
      if (e.error !== "no-speech") endingRef.current = true;
    };
    recognition.onend = () => {
      if (!endingRef.current && restartsSinceResultRef.current < MAX_AUTO_RESTARTS) {
        // Chrome ended the session on its own — restart seamlessly and
        // keep accumulating into the same transcript.
        restartsSinceResultRef.current += 1;
        startSession();
        return;
      }
      clearSilenceTimer();
      setListening(false);
      const transcript = transcriptRef.current.trim();
      if (transcript) onResult(transcript);
      else if (restartsSinceResultRef.current >= MAX_AUTO_RESTARTS) {
        console.error("Speech recognition kept ending with no speech detected — check mic input/permissions.");
      }
    };
    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch (err) {
      console.error("Failed to start speech recognition:", err);
      endingRef.current = true;
      setListening(false);
    }
  }

  useEffect(() => () => {
    endingRef.current = true;
    clearSilenceTimer();
    recognitionRef.current?.stop();
  }, []);

  function toggle() {
    if (!SpeechRecognitionImpl) return;
    if (listening) {
      // Manual override: stop (and send) right away without waiting out
      // the silence timer.
      endingRef.current = true;
      clearSilenceTimer();
      recognitionRef.current?.stop();
      return;
    }
    endingRef.current = false;
    restartsSinceResultRef.current = 0;
    transcriptRef.current = "";
    startSession();
  }

  return { listening, toggle, supported: !!SpeechRecognitionImpl };
}

// The input + send/mic bar, identical in the empty-state hero and the
// follow-up composer below the chat — only the placeholder differs.
function Composer({ placeholder, input, setInput, sendMessage, loading, listening, toggleVoice, voiceSupported }) {
  return (
    <div className="composer-card">
      <input
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && sendMessage()}
        placeholder={listening ? "Listening…" : placeholder}
        disabled={loading}
      />
      <div className="composer-bar">
        <span className="model-tag">2025 T-100 data</span>
        <div className="composer-actions">
          {voiceSupported && (
            <button
              type="button"
              className={`mic-btn ${listening ? "listening" : ""}`}
              onClick={toggleVoice}
              disabled={loading}
              title={listening ? "Stop listening" : "Ask by voice"}
              aria-label={listening ? "Stop listening" : "Ask by voice"}
            >
              <MicIcon />
            </button>
          )}
          <button onClick={() => sendMessage()} disabled={loading || !input.trim()}>
            Send
          </button>
        </div>
      </div>
    </div>
  );
}

// memo() so typing in the composer or the loading spinner toggling doesn't
// re-render (and re-parse the Markdown of) every earlier message bubble —
// each Bubble only re-renders when its own props actually change.
const Bubble = memo(function Bubble({ msg, index, speakingIndex, toggleSpeak, speechOutSupported }) {
  return (
    <div className={`bubble ${msg.role}`}>
      <div className="bubble-content">
        {msg.role === "assistant"
          ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
          : msg.content}
        {msg.role === "assistant" && speechOutSupported && (
          <button
            type="button"
            className={`speak-btn ${speakingIndex === index ? "speaking" : ""}`}
            onClick={() => toggleSpeak(index, msg.content)}
            title={speakingIndex === index ? "Stop reading" : "Read answer aloud"}
            aria-label={speakingIndex === index ? "Stop reading" : "Read answer aloud"}
          >
            <SpeakerIcon active={speakingIndex === index} />
            {speakingIndex === index ? "Stop" : "Listen"}
          </button>
        )}
      </div>
    </div>
  );
});

export default function App() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const { listening, toggle: toggleVoice, supported: voiceSupported } =
    useVoiceInput((transcript) => sendMessage(transcript));
  const { speakingIndex, toggle: toggleSpeak, stop: stopSpeaking, supported: speechOutSupported } = useVoiceOutput();

  // Back to the hero screen without a page reload — also stops anything
  // still running in the background (an in-progress recording, an answer
  // being read aloud) rather than leaving it going after you "leave."
  // Named (and labeled) "Back", not "New chat" — the backend keeps one
  // shared Gemini conversation for the process lifetime, so this clears
  // the view but doesn't actually reset what the model remembers.
  function goBack() {
    if (listening) toggleVoice();
    stopSpeaking();
    setMessages([]);
    setInput("");
  }

  async function sendMessage(text) {
    const question = (text ?? input).trim();
    if (!question || loading) return;

    setMessages((m) => [...m, { role: "user", content: question }]);
    setInput("");
    setLoading(true);

    try {
      const res = await fetch(API_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question }),
      });
      const data = await res.json();
      setMessages((m) => [...m, { role: "assistant", content: data.answer }]);
    } catch {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: "Error reaching the agent. Is the backend running on port 8000?" },
      ]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app">
      {messages.length === 0 ? (
        <div className="hero">
          <h1 className="hero-title">Airport Investment Intelligence</h1>
          <p className="hero-sub">Ask about US airport capacity, congestion, and expansion opportunities.</p>

          <Composer
            placeholder="How can I help you today?"
            input={input} setInput={setInput} sendMessage={sendMessage} loading={loading}
            listening={listening} toggleVoice={toggleVoice} voiceSupported={voiceSupported}
          />

          <div className="chips">
            {SAMPLE_QUESTIONS.map((q) => (
              <button key={q} className="chip" onClick={() => sendMessage(q)}>
                {q.length > 42 ? q.slice(0, 42) + "…" : q}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <>
          <header className="header">
            <h2>Airport Investment Intelligence</h2>
            <button type="button" className="back-btn" onClick={goBack}>
              <BackIcon />
              Back
            </button>
          </header>

          <div className="chat">
            {messages.map((msg, i) => (
              <Bubble
                key={i}
                msg={msg}
                index={i}
                speakingIndex={speakingIndex}
                toggleSpeak={toggleSpeak}
                speechOutSupported={speechOutSupported}
              />
            ))}
            {loading && (
              <div className="bubble assistant">
                <div className="bubble-content typing">Analyzing</div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          <div className="composer-wrap">
            <Composer
              placeholder="Ask a follow-up…"
              input={input} setInput={setInput} sendMessage={sendMessage} loading={loading}
              listening={listening} toggleVoice={toggleVoice} voiceSupported={voiceSupported}
            />
          </div>
        </>
      )}
    </div>
  );
}