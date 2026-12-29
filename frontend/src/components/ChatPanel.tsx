import React, { useEffect, useRef, useState } from 'react';
import {
  AudioLines,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Mic,
  MicOff,
  Send,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
  Wrench,
} from 'lucide-react';
import * as api from '../api/client';
import type { ChatMemory, ChatMessage, Dish, Order, UserProfile } from '../types';
import {
  buildDishIndexFromToolCalls,
  buildRestaurantIndexFromToolCalls,
  deriveShieldBadges,
  extractPlacedOrderIds,
  extractRestaurantGroups,
  hasCriticalTextDetails,
} from '../utils/guardrails';
import { AIResponse } from './AIResponse';
import { DishImage } from './DishImage';
import { GenieMascot } from './GenieMascot';
import { OrderTrackerCard } from './OrderTrackerCard';
import { RestaurantGroup } from './RestaurantGroup';
import { VoiceAgentBar } from './VoiceAgentBar';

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
  onViewMenu: (restaurantId: string) => void;
}

const QUICK_CHIPS = [
  { label: '🍽️ Order dinner < ₹500', style: 'yellow', prompt: 'Order dinner under 500 rupees matching my diet and allergies' },
  { label: '🥗 Something healthy', style: 'mint', prompt: 'Find me something healthy matching my diet and allergies' },
  { label: '🌶️ Less spicy', style: '', prompt: 'Suggest mild, less spicy options under 350 rupees' },
  { label: '⭐ Your usual', style: '', prompt: 'Show me my usual favorite from past orders' },
  { label: '🎲 Surprise me', style: '', prompt: 'Surprise me with a top-rated safe dish in my city' },
  { label: 'Hinglish 🇮🇳', style: '', prompt: 'Yaar kuch spicy veg khana under 300 rupees batao, peanut mat dalna' },
];

function getCompactPlaceholder(city: string): string {
  return city ? `Ask Twiggy Genie... (e.g., order butter chicken)` : 'Ask Twiggy Genie...';
}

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
  memory,
  onSend,
  onStop,
  onAddDish,
  onOrderUpdated,
  onViewMenu,
}) => {
  const [input, setInput] = useState('');
  const [openTraces, setOpenTraces] = useState<Record<string, boolean>>({});
  const [voiceLang, setVoiceLang] = useState<'en-IN' | 'hi-IN'>('en-IN');
  const [listening, setListening] = useState(false);
  const [voiceAgentActive, setVoiceAgentActive] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const lastSpokenRef = useRef<string | number | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const recRef = useRef<SpeechRecLike | null>(null);
  const ttsAbortRef = useRef<AbortController | null>(null);
  const ttsAudioRef = useRef<HTMLAudioElement | null>(null);
  const ttsUrlRef = useRef<string | null>(null);

  const SpeechCtor =
    typeof window !== 'undefined'
      ? ((window as unknown as Record<string, unknown>).SpeechRecognition ||
          (window as unknown as Record<string, unknown>).webkitSpeechRecognition)
      : null;
  const voiceSupported = Boolean(SpeechCtor);
  const ttsSupported = typeof window !== 'undefined' && 'speechSynthesis' in window;

  const stopSpeaking = () => {
    ttsAbortRef.current?.abort();
    ttsAbortRef.current = null;
    if (ttsAudioRef.current) {
      ttsAudioRef.current.pause();
      ttsAudioRef.current = null;
    }
    if (ttsUrlRef.current) {
      URL.revokeObjectURL(ttsUrlRef.current);
      ttsUrlRef.current = null;
    }
    if (ttsSupported) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // ignore
      }
    }
    setSpeakingId(null);
  };

  const speakText = (id: string | number, rawText: string) => {
    const clean = rawText
      .replace(/[*_`#]/g, '')
      .replace(/₹/g, 'rupees ')
      .replace(/\s+/g, ' ')
      .trim();
    if (!clean) return;
    stopSpeaking();
    setSpeakingId(String(id));

    const fallbackBrowser = () => {
      if (!ttsSupported) {
        setSpeakingId(null);
        return;
      }
      const utter = new SpeechSynthesisUtterance(clean);
      utter.lang = voiceLang;
      utter.rate = 1.02;
      utter.onend = () => setSpeakingId(null);
      utter.onerror = () => setSpeakingId(null);
      window.speechSynthesis.speak(utter);
    };

    const controller = new AbortController();
    ttsAbortRef.current = controller;
    api
      .synthesizeSpeech(token, clean, voiceLang, controller.signal)
      .then((wavBlob) => {
        if (controller.signal.aborted) return;
        const url = URL.createObjectURL(wavBlob);
        ttsUrlRef.current = url;
        const audio = new Audio(url);
        ttsAudioRef.current = audio;
        audio.onended = () => stopSpeaking();
        audio.onerror = () => {
          stopSpeaking();
          fallbackBrowser();
        };
        audio.play().catch(() => {
          stopSpeaking();
          fallbackBrowser();
        });
      })
      .catch(() => {
        if (!controller.signal.aborted) fallbackBrowser();
      });
  };

  useEffect(() => {
    if (!ttsEnabled || voiceAgentActive) return;
    const last = [...messages].reverse().find((m) => m.role === 'assistant' && !m.streaming && m.content);
    if (last && last.id !== lastSpokenRef.current) {
      lastSpokenRef.current = last.id;
      speakText(last.id, last.content);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages, ttsEnabled, voiceAgentActive]);

  useEffect(() => () => stopSpeaking(), []);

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

  const firstName = (profile.full_name || 'there').split(' ')[0];
  const userInitial = firstName.charAt(0).toUpperCase() || 'U';
  const allSessionToolCalls = messages.flatMap((m) => m.tool_calls ?? []);
  const sessionDishIndex = buildDishIndexFromToolCalls(allSessionToolCalls);
  const sessionRestaurantIndex = buildRestaurantIndexFromToolCalls(allSessionToolCalls);

  return (
    <div className="chat-panel">
      <div className="chat-messages">
        {/* Welcoming Hero Banner & Suggestions (shown on empty chat so active threads stay clean) */}
        {messages.length === 0 && (
          <>
            <div className="hero-banner">
              <div className="hero-banner-left">
                <GenieMascot size={62} waving />
                <div>
                  <h1 className="hero-title">Hungry? Just ask Twiggy Genie! 🍲</h1>
                  <p className="hero-subtitle">
                    Find, customize and order food with AI — just the way you like it.
                  </p>
                </div>
              </div>
              <div className="hero-dish-circle">
                <DishImage
                  src="/images/dishes/masala-dosa.jpg"
                  alt="Featured Indian food"
                  style={{ width: '100%', height: '100%' }}
                />
              </div>
            </div>

            <div className="msg-row assistant">
              <GenieMascot size={32} />
              <div className="msg-bubble-wrap">
                <div className="msg-bubble">
                  <strong>Hi {firstName}! 👋 I&apos;m Twiggy Genie, your personal food-ordering agent.</strong>
                  <div style={{ marginTop: 3, color: 'var(--text-muted)' }}>
                    Tell me what you&apos;re craving, and I&apos;ll find the best options in{' '}
                    <strong>{profile.city}</strong> — strictly respecting your{' '}
                    <strong>{profile.diet}</strong> diet
                    {profile.allergens.length > 0 ? `, no ${profile.allergens.join(', ')}` : ''}
                    {profile.default_budget ? `, under ₹${profile.default_budget}` : ''}.
                  </div>
                  {memory?.favorite_restaurants?.[0] && (
                    <div style={{ marginTop: 6, fontSize: 12, color: 'var(--mint-text)', fontWeight: 600 }}>
                      Your usual spot: {memory.favorite_restaurants[0].name}
                    </div>
                  )}
                </div>
              </div>
            </div>

            <div className="chip-row">
              {QUICK_CHIPS.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  className={`chip-btn ${chip.style}`}
                  onClick={() => onSend(chip.prompt)}
                  disabled={sending}
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </>
        )}

        {/* Chat Messages */}
        {messages.map((msg) => {
          if (msg.role === 'user') {
            return (
              <div key={msg.id} className="msg-row user">
                <div className="msg-bubble-wrap user-wrap">
                  <div className="msg-bubble">{msg.content}</div>
                </div>
                <div className="avatar-circle sm">{userInitial}</div>
              </div>
            );
          }

          const badges = deriveShieldBadges(msg.tool_calls ?? [], msg.guardrail_flags ?? []);
          const { groups: restaurantGroups, duplicateNames, hasSafeSwaps } = !msg.streaming
            ? extractRestaurantGroups(msg.tool_calls ?? [], {
                sessionDishIndex,
                sessionRestaurantIndex,
                contentText: msg.content,
              })
            : { groups: [], duplicateNames: new Set<string>(), hasSafeSwaps: false };

          const hasGroups = restaurantGroups.length > 0;
          const compactRecommendation =
            hasGroups && !hasCriticalTextDetails(msg.tool_calls ?? [], msg.content);

          const orderIds = Array.from(
            new Set([...(msg.trackedOrderIds ?? []), ...extractPlacedOrderIds(msg.tool_calls ?? [])]),
          );
          const traceKey = String(msg.id);
          const isTraceOpen = openTraces[traceKey] ?? false;

          return (
            <div key={msg.id} className="msg-row assistant">
              <div className="assistant-avatar-slot">
                <GenieMascot size={30} />
              </div>
              <div className={`msg-bubble-wrap ${hasGroups ? 'wide' : ''}`}>
                <AIResponse
                  content={msg.content}
                  streaming={msg.streaming}
                  statusText={msg.statusText}
                  badges={badges}
                  compactRecommendation={compactRecommendation}
                />

                {/* Restaurant-First Grouped Food Recommendations */}
                {hasGroups && (
                  <div className="rest-groups-stack">
                    {hasSafeSwaps && (
                      <div className="rest-groups-swap-banner">
                        <Sparkles size={12} /> Safe-swap alternatives matching your profile
                      </div>
                    )}
                    {restaurantGroups.map((group, idx) => (
                      <RestaurantGroup
                        key={group.id}
                        group={group}
                        isBestMatch={idx === 0 && !group.has_safe_swap}
                        duplicateNames={duplicateNames}
                        onAddDish={onAddDish}
                        onViewMenu={onViewMenu}
                      />
                    ))}
                  </div>
                )}

                {/* G3 Live SSE Order Tracker */}
                {orderIds.map((oid) => (
                  <OrderTrackerCard
                    key={oid}
                    token={token}
                    orderId={oid}
                    onOrderUpdated={onOrderUpdated}
                  />
                ))}

                {/* Compact Footer Row: Trace Toggle + Speak + Meta */}
                {!msg.streaming && (msg.tool_calls?.length > 0 || msg.latency_ms || msg.model || msg.content) && (
                  <div className="msg-meta">
                    {msg.tool_calls && msg.tool_calls.length > 0 && (
                      <button
                        type="button"
                        className="msg-meta-btn"
                        onClick={() => toggleTrace(msg.id)}
                        title="View tool execution details"
                      >
                        <Wrench size={11} />
                        Details ({msg.tool_calls.length})
                        {isTraceOpen ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
                      </button>
                    )}
                    {msg.model && <span className="mono">{msg.model}</span>}
                    {msg.latency_ms ? <span>{Math.round(msg.latency_ms)} ms</span> : null}
                    {msg.memory_used ? (
                      <span style={{ color: 'var(--mint-text)', fontWeight: 700 }}>G2 memory</span>
                    ) : null}
                    {msg.content && (
                      <button
                        type="button"
                        className="msg-meta-btn"
                        onClick={() =>
                          speakingId === String(msg.id)
                            ? stopSpeaking()
                            : speakText(msg.id, msg.content)
                        }
                      >
                        {speakingId === String(msg.id) ? <VolumeX size={11} /> : <Volume2 size={11} />}
                        {speakingId === String(msg.id) ? 'Stop' : 'Speak'}
                      </button>
                    )}
                  </div>
                )}

                {/* Expandable MCP Tool Execution Trace */}
                {isTraceOpen && msg.tool_calls && msg.tool_calls.length > 0 && (
                  <div className="trace-card">
                    <div className="trace-list">
                      {msg.tool_calls.map((tc, i) => (
                        <div key={`${tc.tool_name}-${i}`} className={`trace-item ${tc.is_error ? 'error' : ''}`}>
                          <div className="trace-head">
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                              <CheckCircle2 size={13} color={tc.is_error ? '#DC2626' : '#16A34A'} />
                              {tc.tool_name}
                              {tc.error_code ? ` (${tc.error_code})` : ''}
                            </span>
                            {tc.duration_ms !== undefined && (
                              <span style={{ color: '#16A34A', fontWeight: 700, fontSize: 11 }}>
                                ✓ {Math.round(tc.duration_ms)} ms
                              </span>
                            )}
                          </div>
                          <div className="trace-args">{JSON.stringify(tc.arguments)}</div>
                          {tc.error_message && (
                            <div style={{ color: '#B91C1C', fontSize: 11 }}>{tc.error_message}</div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>

      {/* Fixed Bottom Chat Input Bar */}
      <div className="chat-composer-wrap">
        <VoiceAgentBar
          token={token}
          active={voiceAgentActive}
          lang={voiceLang}
          sending={sending}
          messages={messages}
          onLangChange={setVoiceLang}
          onSendUtterance={onSend}
          onClose={() => setVoiceAgentActive(false)}
        />

        {messages.length > 0 && !voiceAgentActive && (
          <div className="composer-chips">
            {QUICK_CHIPS.slice(0, 5).map((chip) => (
              <button
                key={chip.label}
                type="button"
                className={`chip-btn ${chip.style}`}
                style={{ padding: '4px 10px', fontSize: 11.5 }}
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
            <button
              type="button"
              className={`btn btn-icon btn-ghost mic-btn ${listening ? 'listening' : ''}`}
              onClick={toggleVoice}
              title={listening ? 'Stop listening' : `Push-to-talk (${voiceLang})`}
            >
              {listening ? <MicOff size={18} /> : <Mic size={18} />}
            </button>
          )}

          <button
            type="button"
            className="btn btn-icon btn-ghost"
            style={ttsEnabled ? { color: '#16A34A' } : undefined}
            onClick={() => {
              if (ttsEnabled) stopSpeaking();
              setTtsEnabled((v) => !v);
            }}
            title={ttsEnabled ? 'Disable auto TTS readback' : 'Enable auto TTS readback'}
          >
            {ttsEnabled ? <Volume2 size={17} /> : <VolumeX size={17} />}
          </button>

          <button
            type="button"
            className="btn btn-sm"
            style={{ padding: '4px 8px', fontSize: 11.5, borderRadius: 8 }}
            onClick={() => setVoiceLang((l) => (l === 'en-IN' ? 'hi-IN' : 'en-IN'))}
            title="Switch language: EN (English) / HI (Hinglish)"
          >
            {voiceLang === 'en-IN' ? 'EN ▾' : 'HI ▾'}
          </button>

          <textarea
            className="composer-input"
            rows={1}
            value={input}
            placeholder={
              listening
                ? `Listening (${voiceLang})...`
                : getCompactPlaceholder(profile.city)
            }
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSubmit();
              }
            }}
          />

          <button
            type="button"
            className={`btn btn-sm ${voiceAgentActive ? 'btn-emerald' : ''}`}
            style={{ borderRadius: 999, padding: '6px 10px', fontSize: 11.5, whiteSpace: 'nowrap' }}
            onClick={() => {
              if (listening && recRef.current) {
                recRef.current.stop();
                setListening(false);
              }
              stopSpeaking();
              setVoiceAgentActive((v) => !v);
            }}
            title="Hands-free Voice Agent (local faster-whisper + kokoro-onnx)"
          >
            <AudioLines size={14} />
            {voiceAgentActive ? 'Voice On' : 'Voice'}
          </button>

          {sending ? (
            <button type="button" className="btn btn-danger btn-icon" onClick={onStop} title="Stop">
              <Square size={16} />
            </button>
          ) : (
            <button
              type="submit"
              className="btn btn-primary btn-icon"
              disabled={!input.trim()}
              title="Send message"
              style={{ width: 38, height: 38, borderRadius: 12 }}
            >
              <Send size={16} />
            </button>
          )}
        </form>
      </div>
    </div>
  );
};
