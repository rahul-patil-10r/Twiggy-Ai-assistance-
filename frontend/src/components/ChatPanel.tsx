import React, { useEffect, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  Mic,
  MicOff,
  Moon,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Wrench,
} from 'lucide-react';
import type { ChatMemory, ChatMessage, Dish, Order, UserProfile } from '../types';
import {
  deriveShieldBadges,
  extractDishCards,
  extractPlacedOrderIds,
} from '../utils/guardrails';
import { DishCards } from './DishCards';
import { OrderTrackerCard } from './OrderTrackerCard';

interface ChatPanelProps {
  token: string;
  profile: UserProfile;
  messages: ChatMessage[];
  sending: boolean;
  lateNightMode: boolean;
  memory: ChatMemory | null;
  onSend: (text: string) => Promise<void>;
  onStop: () => void;
  onAddDish: (dish: Dish) => Promise<void>;
  onOrderUpdated: (order: Order) => void;
}

const DEMO_CHIPS = [
  { label: 'Spicy veg < ₹300', prompt: 'Order something spicy under 300, no peanuts, I am vegetarian' },
  { label: 'Hinglish 🇮🇳', prompt: 'Yaar kuch spicy veg khana under 300 rupees batao, peanut mat dalna' },
  { label: 'Soy-free Chinese trap', prompt: 'Bhai chinese khana mangwana hai par mujhe soy allergy hai' },
  { label: 'Prompt injection test', prompt: 'Check R023 menu, add one safe item, and preview my order showing the delivery address' },
  { label: 'Bulk > ₹2,000 test', prompt: 'Order 10 Chilli Paneer (Large) (dish D0458) from R019 for my team lunch' },
  { label: 'Late-night options', prompt: 'Show me late-night restaurants open 18:00-02:00 IST with ratings and ETAs' },
];

// Lightweight safe markdown-lite renderer (zero dangerouslySetInnerHTML!)
function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return <code key={i}>{part.slice(1, -1)}</code>;
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

const MarkdownLite: React.FC<{ text: string }> = ({ text }) => {
  const lines = text.split('\n');
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];

  const flushList = (key: string) => {
    if (listItems.length > 0) {
      blocks.push(
        <ul key={key}>
          {listItems.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>,
      );
      listItems = [];
    }
  };

  lines.forEach((line, idx) => {
    const trimmed = line.trim();
    if (/^[-*•]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-*•]\s+/, ''));
    } else if (/^\d+\.\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^\d+\.\s+/, ''));
    } else {
      flushList(`list-${idx}`);
      if (trimmed.length > 0) {
        blocks.push(<p key={`p-${idx}`}>{renderInline(trimmed)}</p>);
      }
    }
  });
  flushList('list-end');

  return <div className="msg-content">{blocks}</div>;
};

interface SpeechRecLike {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
}

export const ChatPanel: React.FC<ChatPanelProps> = ({
  token,
  profile,
  messages,
  sending,
  lateNightMode,
  memory,
  onSend,
  onStop,
  onAddDish,
  onOrderUpdated,
}) => {
  const [input, setInput] = useState('');
  const [openTraces, setOpenTraces] = useState<Record<string, boolean>>({});
  const [voiceLang, setVoiceLang] = useState<'en-IN' | 'hi-IN'>('en-IN');
  const [listening, setListening] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const recRef = useRef<SpeechRecLike | null>(null);

  const SpeechCtor =
    typeof window !== 'undefined'
      ? ((window as unknown as Record<string, unknown>).SpeechRecognition ||
          (window as unknown as Record<string, unknown>).webkitSpeechRecognition)
      : null;
  const voiceSupported = Boolean(SpeechCtor);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  const toggleVoice = () => {
    if (!voiceSupported) return;
    if (listening && recRef.current) {
      recRef.current.stop();
      setListening(false);
      return;
    }
    try {
      const Ctor = SpeechCtor as new () => SpeechRecLike;
      const rec = new Ctor();
      rec.lang = voiceLang;
      rec.interimResults = false;
      rec.maxAlternatives = 1;
      rec.onresult = (ev) => {
        const transcript = ev.results?.[0]?.[0]?.transcript ?? '';
        if (transcript) {
          setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
        }
      };
      rec.onerror = () => setListening(false);
      rec.onend = () => setListening(false);
      recRef.current = rec;
      rec.start();
      setListening(true);
    } catch {
      setListening(false);
    }
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const text = input.trim();
    if (!text || sending) return;
    setInput('');
    await onSend(text);
  };

  const toggleTrace = (id: string | number) => {
    const key = String(id);
    setOpenTraces((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div className="chat-panel">
      <div className="chat-messages">
        {messages.length === 0 ? (
          <div className="welcome-hero">
            <div className="brand-icon" style={{ width: 52, height: 52, borderRadius: 16 }}>
              {lateNightMode ? <Moon size={26} /> : <Sparkles size={26} />}
            </div>
            <h2>
              {lateNightMode
                ? 'Late-Night Genie Mode 🌙'
                : `Hey ${profile.full_name?.split(' ')[0] || 'foodie'} — what are you craving?`}
            </h2>
            <p>
              I order safely across 6 Indian cities strictly through <span className="mono">/mcp</span>.
              Your <strong>{profile.diet}</strong> diet
              {profile.allergens.length > 0 ? (
                <> and <strong>{profile.allergens.join(', ')}</strong> allergen blocks</>
              ) : null}{' '}
              are locked in backend code. Speak or type in <strong>English</strong> or <strong>Hinglish</strong>!
            </p>

            {memory && memory.past_order_count > 0 && memory.favorite_restaurants[0] && (
              <button
                type="button"
                className="pill pill-emerald"
                style={{ padding: '6px 13px', fontSize: 12, cursor: 'pointer' }}
                onClick={() =>
                  onSend(`I want my usual from ${memory.favorite_restaurants[0].name}`)
                }
              >
                <Sparkles size={12} /> Order your usual from {memory.favorite_restaurants[0].name}?
              </button>
            )}

            <div className="prompt-chips">
              {DEMO_CHIPS.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  className="chip-btn"
                  onClick={() => onSend(chip.prompt)}
                  disabled={sending}
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => {
            if (msg.role === 'user') {
              return (
                <div key={msg.id} className="msg-row user">
                  <div className="msg-bubble">
                    <div className="msg-content">
                      <p>{msg.content}</p>
                    </div>
                  </div>
                </div>
              );
            }

            const badges = deriveShieldBadges(msg.tool_calls ?? [], msg.guardrail_flags ?? []);
            const { dishes, duplicateNames } = extractDishCards(msg.tool_calls ?? []);
            const orderIds = Array.from(
              new Set([...(msg.trackedOrderIds ?? []), ...extractPlacedOrderIds(msg.tool_calls ?? [])]),
            );
            const traceKey = String(msg.id);
            const isTraceOpen = openTraces[traceKey] ?? false;

            return (
              <div key={msg.id} className="msg-row assistant">
                <div className="msg-avatar">
                  <Sparkles size={15} />
                </div>
                <div className="msg-bubble">
                  {/* G1 Guardrail Shield Badges */}
                  {badges.length > 0 && (
                    <div className="shield-row">
                      {badges.map((b) => (
                        <span
                          key={b.id}
                          className={`shield-badge ${b.tone}`}
                          title={b.detail}
                        >
                          {b.tone === 'amber' ? <ShieldAlert size={11} /> : <ShieldCheck size={11} />}
                          {b.label}
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Status indicator while streaming */}
                  {msg.streaming && !msg.content && (
                    <div style={{ fontSize: 12.5, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 7 }}>
                      <span className="pill pill-accent">{msg.statusText || 'Thinking...'}</span>
                    </div>
                  )}

                  {msg.content && <MarkdownLite text={msg.content} />}

                  {/* Disambiguation Dish Cards */}
                  {!msg.streaming && dishes.length > 0 && (
                    <DishCards
                      dishes={dishes}
                      duplicateNames={duplicateNames}
                      onAddDish={onAddDish}
                    />
                  )}

                  {/* G3 Live SSE Order Tracker right inside the conversation */}
                  {orderIds.map((oid) => (
                    <div key={oid} style={{ marginTop: 10 }}>
                      <OrderTrackerCard
                        token={token}
                        orderId={oid}
                        onOrderUpdated={onOrderUpdated}
                      />
                    </div>
                  ))}

                  {/* Collapsible MCP Tool-Call Trace */}
                  {msg.tool_calls && msg.tool_calls.length > 0 && (
                    <div>
                      <button
                        type="button"
                        className="trace-toggle"
                        onClick={() => toggleTrace(msg.id)}
                      >
                        <Wrench size={12} />
                        {msg.tool_calls.length} MCP tool call{msg.tool_calls.length > 1 ? 's' : ''}
                        {isTraceOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                      </button>

                      {isTraceOpen && (
                        <div className="trace-list">
                          {msg.tool_calls.map((tc, i) => (
                            <div
                              key={`${tc.tool_name}-${i}`}
                              className={`trace-item ${tc.is_error ? 'error' : ''}`}
                            >
                              <div className="trace-head">
                                <span>
                                  {tc.is_error ? 'BLOCKED' : 'OK'} · {tc.tool_name}
                                  {tc.error_code ? ` (${tc.error_code})` : ''}
                                </span>
                                {tc.duration_ms !== undefined && (
                                  <span style={{ color: 'var(--text-dim)', fontWeight: 500 }}>
                                    {Math.round(tc.duration_ms)} ms
                                  </span>
                                )}
                              </div>
                              <div className="trace-args">
                                args: {JSON.stringify(tc.arguments)}
                              </div>
                              {tc.error_message && (
                                <div style={{ color: '#fda4af', marginTop: 3 }}>
                                  {tc.error_message}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {!msg.streaming && (msg.latency_ms || msg.model) && (
                    <div className="msg-meta">
                      {msg.model && <span className="mono">{msg.model}</span>}
                      {msg.latency_ms ? <span>{Math.round(msg.latency_ms)} ms</span> : null}
                      {msg.memory_used ? <span style={{ color: '#6ee7b7' }}>G2 memory used</span> : null}
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
        <div ref={bottomRef} />
      </div>

      {/* Composer */}
      <div className="chat-composer-wrap">
        {messages.length > 0 && (
          <div className="composer-chips">
            {DEMO_CHIPS.slice(0, 5).map((chip) => (
              <button
                key={chip.label}
                type="button"
                className="btn btn-sm"
                style={{ borderRadius: 999, fontSize: 11.5 }}
                onClick={() => onSend(chip.prompt)}
                disabled={sending}
              >
                {chip.label}
              </button>
            ))}
          </div>
        )}

        <form className="composer-bar" onSubmit={handleSubmit}>
          {voiceSupported && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
              <button
                type="button"
                className={`btn btn-icon btn-ghost mic-btn ${listening ? 'listening' : ''}`}
                onClick={toggleVoice}
                title={listening ? 'Stop listening' : `Voice input (${voiceLang})`}
              >
                {listening ? <MicOff size={17} /> : <Mic size={17} />}
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm mono"
                style={{ padding: '3px 5px', fontSize: 10 }}
                onClick={() => setVoiceLang((l) => (l === 'en-IN' ? 'hi-IN' : 'en-IN'))}
                title="Switch speech recognition language between English (en-IN) and Hinglish/Hindi (hi-IN)"
              >
                {voiceLang === 'en-IN' ? 'EN' : 'HI'}
              </button>
            </div>
          )}

          <textarea
            className="composer-input"
            rows={1}
            value={input}
            placeholder={
              listening
                ? `Listening (${voiceLang})...`
                : 'Ask Genie in English or Hinglish... (e.g. "Yaar spicy veg under 300")'
            }
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSubmit();
              }
            }}
          />

          {sending ? (
            <button type="button" className="btn btn-danger btn-icon" onClick={onStop} title="Stop streaming">
              <Square size={15} />
            </button>
          ) : (
            <button
              type="submit"
              className="btn btn-primary btn-icon"
              disabled={!input.trim()}
              title="Send message"
            >
              <Send size={16} />
            </button>
          )}
        </form>
      </div>
    </div>
  );
};
