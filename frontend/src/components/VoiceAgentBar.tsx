import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AudioLines, Mic, MicOff, PhoneOff, Volume2 } from 'lucide-react';
import * as api from '../api/client';
import type { ChatMessage } from '../types';

export type VoiceAgentState =
  | 'idle'
  | 'listening'
  | 'transcribing'
  | 'thinking'
  | 'speaking'
  | 'paused'
  | 'error';

interface VoiceAgentBarProps {
  token: string;
  active: boolean;
  lang: 'en-IN' | 'hi-IN';
  sending: boolean;
  messages: ChatMessage[];
  onLangChange: (lang: 'en-IN' | 'hi-IN') => void;
  onSendUtterance: (text: string) => Promise<void>;
  onClose: () => void;
}

function pickRecorderMime(): string {
  if (typeof MediaRecorder === 'undefined') return '';
  const candidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
  return candidates.find((c) => MediaRecorder.isTypeSupported(c)) ?? '';
}

function cleanSpeechText(raw: string): string {
  return raw
    .replace(/```[\s\S]*?```/g, '')
    .replace(/[*_`#]/g, '')
    .replace(/₹/g, 'rupees ')
    .replace(/\s+/g, ' ')
    .trim();
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: ((ev: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }>;
}

function getBrowserSpeechRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export const VoiceAgentBar: React.FC<VoiceAgentBarProps> = ({
  token,
  active,
  lang,
  sending,
  messages,
  onLangChange,
  onSendUtterance,
  onClose,
}) => {
  const [agentState, setAgentState] = useState<VoiceAgentState>('idle');
  const [statusText, setStatusText] = useState('');
  const [level, setLevel] = useState(0);
  const [paused, setPaused] = useState(false);
  const [voiceLabel, setVoiceLabel] = useState('Neerja (en-IN)');

  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const bargeStreamRef = useRef<MediaStream | null>(null);
  const bargeCtxRef = useRef<AudioContext | null>(null);
  const bargeRafRef = useRef<number | null>(null);
  const audioElRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const ttsAbortRef = useRef<AbortController | null>(null);
  const restartTimerRef = useRef<number | null>(null);
  const browserRecRef = useRef<SpeechRecognitionLike | null>(null);
  const serverSttReadyRef = useRef<boolean | null>(null);

  const mountedRef = useRef(true);
  const activeRef = useRef(active);
  const pausedRef = useRef(paused);
  const sendingRef = useRef(sending);
  const awaitingReplyRef = useRef(false);
  const lastSpokenIdRef = useRef<string | number | null>(null);
  const langRef = useRef(lang);

  activeRef.current = active;
  pausedRef.current = paused;
  sendingRef.current = sending;
  langRef.current = lang;

  useEffect(() => {
    setVoiceLabel(lang === 'hi-IN' ? 'Swara (hi-IN)' : 'Neerja (en-IN)');
  }, [lang]);

  const clearRestartTimer = () => {
    if (restartTimerRef.current !== null) {
      window.clearTimeout(restartTimerRef.current);
      restartTimerRef.current = null;
    }
  };

  const stopBargeMonitor = useCallback(() => {
    if (bargeRafRef.current !== null) {
      cancelAnimationFrame(bargeRafRef.current);
      bargeRafRef.current = null;
    }
    if (bargeCtxRef.current) {
      bargeCtxRef.current.close().catch(() => {});
      bargeCtxRef.current = null;
    }
    if (bargeStreamRef.current) {
      bargeStreamRef.current.getTracks().forEach((t) => t.stop());
      bargeStreamRef.current = null;
    }
  }, []);

  const stopAudioPlayback = useCallback(() => {
    stopBargeMonitor();
    ttsAbortRef.current?.abort();
    ttsAbortRef.current = null;
    if (audioElRef.current) {
      audioElRef.current.pause();
      audioElRef.current.onended = null;
      audioElRef.current.onerror = null;
      audioElRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // ignore
      }
    }
  }, [stopBargeMonitor]);

  const stopRecording = useCallback((discard = true) => {
    if (browserRecRef.current) {
      const br = browserRecRef.current;
      browserRecRef.current = null;
      br.onresult = null;
      br.onerror = null;
      br.onend = null;
      try {
        br.abort();
      } catch {
        // ignore
      }
    }
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    setLevel(0);
    const rec = recorderRef.current;
    recorderRef.current = null;
    if (rec && rec.state !== 'inactive') {
      if (discard) {
        rec.ondataavailable = null;
        rec.onstop = null;
      }
      try {
        rec.stop();
      } catch {
        // ignore
      }
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
  }, []);

  const startListeningRef = useRef<() => Promise<void>>(async () => {});

  const scheduleListen = useCallback((delayMs: number) => {
    clearRestartTimer();
    restartTimerRef.current = window.setTimeout(() => {
      restartTimerRef.current = null;
      if (mountedRef.current && activeRef.current && !pausedRef.current && !sendingRef.current) {
        startListeningRef.current();
      }
    }, delayMs);
  }, []);

  // Monitor mic while Genie speaks so user can naturally cut in (barge-in!)
  const startBargeMonitor = useCallback(async () => {
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) return;
    stopBargeMonitor();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (!mountedRef.current || !activeRef.current || !audioElRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      bargeStreamRef.current = stream;
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      bargeCtxRef.current = ctx;
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Uint8Array(analyser.fftSize);

      let loudStart: number | null = null;
      // Ignore the first 600ms of playback to avoid echo spike
      const armAt = Date.now() + 600;
      const BARGE_RMS = 0.085;
      const BARGE_HOLD_MS = 320;

      const check = () => {
        if (!mountedRef.current || !activeRef.current || !audioElRef.current) return;
        analyser.getByteTimeDomainData(buf);
        let sumSq = 0;
        for (let i = 0; i < buf.length; i += 1) {
          const v = (buf[i] - 128) / 128;
          sumSq += v * v;
        }
        const rms = Math.sqrt(sumSq / buf.length);
        const now = Date.now();
        if (now >= armAt && rms > BARGE_RMS) {
          if (loudStart === null) loudStart = now;
          if (now - loudStart >= BARGE_HOLD_MS) {
            stopAudioPlayback();
            setStatusText('Listening...');
            startListeningRef.current();
            return;
          }
        } else {
          loudStart = null;
        }
        bargeRafRef.current = requestAnimationFrame(check);
      };
      bargeRafRef.current = requestAnimationFrame(check);
    } catch {
      // ignore if mic cannot open for barge-in
    }
  }, [stopAudioPlayback, stopBargeMonitor]);

  const startBrowserListening = useCallback(() => {
    const Ctor = getBrowserSpeechRecognitionCtor();
    if (!Ctor) {
      setAgentState('error');
      setStatusText(
        'Server STT unavailable and this browser lacks Web Speech API. Try Chrome, Edge, or Safari.',
      );
      return;
    }

    stopAudioPlayback();
    stopRecording(true);
    setStatusText('');

    const recognition = new Ctor();
    recognition.lang = langRef.current;
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    let finalTranscript = '';

    recognition.onresult = (ev) => {
      if (!mountedRef.current || !activeRef.current || pausedRef.current) return;
      let interim = '';
      for (let i = ev.resultIndex; i < ev.results.length; i += 1) {
        const chunk = ev.results[i][0]?.transcript ?? '';
        if (ev.results[i].isFinal) {
          finalTranscript += chunk;
        } else {
          interim += chunk;
        }
      }
      const preview = (finalTranscript || interim).trim();
      if (preview) setStatusText(`"${preview}"`);
    };

    recognition.onerror = (ev) => {
      if (!mountedRef.current || !activeRef.current || pausedRef.current) return;
      const errCode = ev.error ?? '';
      if (errCode === 'no-speech' || errCode === 'aborted') {
        return;
      }
      setAgentState('error');
      setStatusText(
        errCode === 'not-allowed'
          ? 'Microphone permission denied. Allow mic access in browser settings.'
          : `Browser voice recognition error: ${errCode || 'unknown'}`,
      );
    };

    recognition.onend = () => {
      if (browserRecRef.current === recognition) browserRecRef.current = null;
      if (!mountedRef.current || !activeRef.current || pausedRef.current) return;
      const text = finalTranscript.trim();
      if (text) {
        setStatusText(`"${text}"`);
        setAgentState('thinking');
        awaitingReplyRef.current = true;
        onSendUtterance(text).catch((err) => {
          awaitingReplyRef.current = false;
          if (mountedRef.current && activeRef.current && !pausedRef.current) {
            setAgentState('error');
            setStatusText(err instanceof Error ? err.message : 'Failed to send voice message.');
          }
        });
      } else if (!sendingRef.current) {
        scheduleListen(350);
      }
    };

    browserRecRef.current = recognition;
    try {
      recognition.start();
      setAgentState('listening');
    } catch (err) {
      browserRecRef.current = null;
      setAgentState('error');
      setStatusText(err instanceof Error ? err.message : 'Could not start browser voice recognition.');
    }
  }, [onSendUtterance, scheduleListen, stopAudioPlayback, stopRecording]);

  const startListening = useCallback(async () => {
    clearRestartTimer();
    if (!mountedRef.current || !activeRef.current || pausedRef.current || sendingRef.current) return;

    // Check backend STT capability once; fall back smoothly to browser Web Speech API when server lacks Whisper/numpy
    if (serverSttReadyRef.current === null) {
      try {
        const status = await api.getVoiceStatus();
        serverSttReadyRef.current = Boolean(status.stt_ready);
      } catch {
        serverSttReadyRef.current = false;
      }
      if (!mountedRef.current || !activeRef.current || pausedRef.current || sendingRef.current) return;
    }

    if (!serverSttReadyRef.current) {
      startBrowserListening();
      return;
    }

    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      startBrowserListening();
      return;
    }

    stopAudioPlayback();
    stopRecording(true);
    setStatusText('');

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (!mountedRef.current || !activeRef.current || pausedRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      streamRef.current = stream;

      const mime = pickRecorderMime();
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      const chunks: BlobPart[] = [];
      let speechDetected = false;
      let speechStartTs = 0;
      let lastLoudTs = Date.now();
      const recordStartTs = Date.now();

      rec.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunks.push(ev.data);
      };

      rec.onstop = async () => {
        if (rafRef.current !== null) {
          cancelAnimationFrame(rafRef.current);
          rafRef.current = null;
        }
        setLevel(0);
        if (audioCtxRef.current) {
          audioCtxRef.current.close().catch(() => {});
          audioCtxRef.current = null;
        }
        stream.getTracks().forEach((t) => t.stop());
        if (streamRef.current === stream) streamRef.current = null;

        if (!mountedRef.current || !activeRef.current || pausedRef.current) return;
        const blob = new Blob(chunks, { type: rec.mimeType || 'audio/webm' });

        if (!speechDetected || blob.size < 1000) {
          scheduleListen(300);
          return;
        }

        setAgentState('transcribing');
        setStatusText('Understanding your voice...');
        try {
          const langHint = langRef.current === 'hi-IN' ? 'hi' : 'en';
          const stt = await api.transcribeAudio(token, blob, langHint);
          const text = stt.text.trim();
          if (!mountedRef.current || !activeRef.current || pausedRef.current) return;
          if (!text) {
            scheduleListen(250);
            return;
          }
          setStatusText(`"${text}"`);
          setAgentState('thinking');
          awaitingReplyRef.current = true;
          await onSendUtterance(text);
        } catch (err) {
          awaitingReplyRef.current = false;
          const msg = err instanceof Error ? err.message : 'Transcription failed.';
          // If server Whisper isn't installed (503 / missing numpy), switch seamlessly to browser SpeechRecognition
          if (msg.includes('503') || msg.toLowerCase().includes('numpy') || msg.toLowerCase().includes('not installed')) {
            serverSttReadyRef.current = false;
            if (mountedRef.current && activeRef.current && !pausedRef.current) {
              startBrowserListening();
            }
            return;
          }
          if (mountedRef.current && activeRef.current && !pausedRef.current) {
            setAgentState('error');
            setStatusText(msg);
          }
        }
      };

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      audioCtxRef.current = ctx;
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Uint8Array(analyser.fftSize);

      // Tuned so breathing/thinking pauses NEVER cut you off mid-sentence
      const SPEECH_THRESHOLD = 0.028;
      const SILENCE_MS = 2000;
      const MIN_SPEECH_MS = 450;
      const MAX_UTTERANCE_MS = 30000;

      const tick = () => {
        if (!mountedRef.current || !activeRef.current || pausedRef.current || rec.state !== 'recording') {
          return;
        }
        analyser.getByteTimeDomainData(buf);
        let sumSq = 0;
        for (let i = 0; i < buf.length; i += 1) {
          const v = (buf[i] - 128) / 128;
          sumSq += v * v;
        }
        const rms = Math.sqrt(sumSq / buf.length);
        setLevel(Math.min(1, rms * 8));

        const now = Date.now();
        if (rms > SPEECH_THRESHOLD) {
          if (!speechDetected) {
            speechDetected = true;
            speechStartTs = now;
          }
          lastLoudTs = now;
        }

        const shouldFinish =
          (speechDetected && now - lastLoudTs > SILENCE_MS && now - speechStartTs > MIN_SPEECH_MS) ||
          now - recordStartTs > MAX_UTTERANCE_MS;

        if (shouldFinish) {
          try {
            rec.stop();
          } catch {
            // ignore
          }
          return;
        }
        rafRef.current = requestAnimationFrame(tick);
      };

      recorderRef.current = rec;
      rec.start(150);
      setAgentState('listening');
      rafRef.current = requestAnimationFrame(tick);
    } catch (err) {
      setAgentState('error');
      const msg =
        err instanceof Error && err.name === 'NotAllowedError'
          ? 'Microphone permission denied. Allow mic access in browser settings.'
          : err instanceof Error
            ? err.message
            : 'Could not start microphone.';
      setStatusText(msg);
    }
  }, [token, onSendUtterance, scheduleListen, startBrowserListening, stopAudioPlayback, stopRecording]);

  startListeningRef.current = startListening;

  useEffect(() => {
    mountedRef.current = true;
    if (active) {
      const last = [...messages].reverse().find((m) => m.role === 'assistant');
      lastSpokenIdRef.current = last ? last.id : null;
      awaitingReplyRef.current = false;
      setPaused(false);
      pausedRef.current = false;
      startListening();
    } else {
      clearRestartTimer();
      stopRecording(true);
      stopAudioPlayback();
      setAgentState('idle');
      setStatusText('');
      awaitingReplyRef.current = false;
    }
    return () => {
      clearRestartTimer();
      stopRecording(true);
      stopAudioPlayback();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  useEffect(
    () => () => {
      mountedRef.current = false;
      clearRestartTimer();
      stopRecording(true);
      stopAudioPlayback();
    },
    [stopAudioPlayback, stopRecording],
  );

  // Speak Genie's completed reply smoothly in Indian accent, then reopen mic after echo-guard cooldown
  useEffect(() => {
    if (!active) return;
    if (sending) {
      setAgentState('thinking');
      return;
    }
    const lastAssistant = [...messages]
      .reverse()
      .find((m) => m.role === 'assistant' && !m.streaming && m.content);

    if (
      awaitingReplyRef.current &&
      lastAssistant &&
      lastAssistant.id !== lastSpokenIdRef.current
    ) {
      lastSpokenIdRef.current = lastAssistant.id;
      awaitingReplyRef.current = false;
      const clean = cleanSpeechText(lastAssistant.content);
      if (!clean || pausedRef.current) {
        if (!pausedRef.current) scheduleListen(450);
        return;
      }

      stopRecording(true);
      stopAudioPlayback();
      setAgentState('speaking');
      setStatusText(`Speaking with ${langRef.current === 'hi-IN' ? 'Swara (HI-IN)' : 'Neerja (EN-IN)'} — talk anytime to interrupt`);

      const fallbackBrowserSpeak = () => {
        if (!('speechSynthesis' in window) || pausedRef.current || !activeRef.current) {
          if (mountedRef.current && activeRef.current && !pausedRef.current) scheduleListen(550);
          return;
        }
        const utter = new SpeechSynthesisUtterance(clean);
        utter.lang = langRef.current;
        utter.rate = 0.98;
        utter.onend = () => {
          if (mountedRef.current && activeRef.current && !pausedRef.current) {
            scheduleListen(550);
          }
        };
        utter.onerror = () => {
          if (mountedRef.current && activeRef.current && !pausedRef.current) scheduleListen(550);
        };
        window.speechSynthesis.speak(utter);
      };

      const controller = new AbortController();
      ttsAbortRef.current = controller;
      api
        .synthesizeSpeech(token, clean, langRef.current, controller.signal)
        .then((audioBlob) => {
          if (!mountedRef.current || !activeRef.current || pausedRef.current || controller.signal.aborted) {
            return;
          }
          const url = URL.createObjectURL(audioBlob);
          audioUrlRef.current = url;
          const el = new Audio(url);
          audioElRef.current = el;
          el.onended = () => {
            stopAudioPlayback();
            // 550ms echo-guard cooldown before reopening mic so Genie never hears its own tail
            if (mountedRef.current && activeRef.current && !pausedRef.current) {
              scheduleListen(550);
            }
          };
          el.onerror = () => {
            stopAudioPlayback();
            fallbackBrowserSpeak();
          };
          el.play()
            .then(() => {
              startBargeMonitor();
            })
            .catch(() => {
              stopAudioPlayback();
              fallbackBrowserSpeak();
            });
        })
        .catch(() => {
          if (!controller.signal.aborted) fallbackBrowserSpeak();
        });
    }
  }, [active, sending, messages, token, scheduleListen, startBargeMonitor, stopAudioPlayback, stopRecording]);

  if (!active) return null;

  const handleOrbClick = () => {
    if (agentState === 'listening' && browserRecRef.current) {
      try {
        browserRecRef.current.stop();
      } catch {
        // ignore
      }
      return;
    }
    if (agentState === 'listening' && recorderRef.current?.state === 'recording') {
      recorderRef.current.stop();
      return;
    }
    if (agentState === 'speaking') {
      stopAudioPlayback();
      setPaused(false);
      pausedRef.current = false;
      startListening();
      return;
    }
    if (agentState === 'paused' || agentState === 'idle' || agentState === 'error') {
      setPaused(false);
      pausedRef.current = false;
      startListening();
    }
  };

  const defaultLabel =
    agentState === 'listening'
      ? `Listening (${lang === 'en-IN' ? 'Indian English' : 'Hinglish'}) — speak naturally`
      : agentState === 'transcribing'
        ? 'Understanding your voice...'
        : agentState === 'thinking'
          ? 'Genie is checking /mcp & guardrails...'
          : agentState === 'speaking'
            ? 'Speaking — talk over or tap orb to interrupt'
            : agentState === 'paused'
              ? 'Paused — tap orb to resume'
              : 'Ready — tap orb to speak';

  return (
    <div className="voice-agent-bar" role="region" aria-label="Indian-accent Voice Agent">
      <button
        type="button"
        className={`voice-orb ${agentState}`}
        onClick={handleOrbClick}
        style={
          agentState === 'listening'
            ? { transform: `scale(${1 + level * 0.14})` }
            : undefined
        }
        title={
          agentState === 'speaking'
            ? 'Interrupt & speak'
            : agentState === 'listening'
              ? 'Send utterance now'
              : 'Start listening'
        }
      >
        {agentState === 'speaking' ? (
          <Volume2 size={20} />
        ) : agentState === 'thinking' || agentState === 'transcribing' ? (
          <AudioLines size={20} />
        ) : agentState === 'paused' || agentState === 'error' ? (
          <MicOff size={20} />
        ) : (
          <Mic size={20} />
        )}
      </button>

      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', fontSize: 12.5, fontWeight: 700 }}>
          <span>Voice Agent</span>
          <span className="pill pill-indigo mono" style={{ fontSize: 9.5 }}>
            {voiceLabel}
          </span>
          <span className="pill pill-emerald" style={{ fontSize: 9.5 }}>
            {agentState}
          </span>
        </div>
        <div className="voice-agent-status">{statusText || defaultLabel}</div>
        {agentState === 'listening' && (
          <div style={{ height: 3, borderRadius: 99, background: 'rgba(32,41,56,0.1)', overflow: 'hidden', marginTop: 5 }}>
            <div style={{ width: `${Math.max(4, Math.round(level * 100))}%`, height: '100%', background: '#16A34A', transition: 'width 60ms linear' }} />
          </div>
        )}
      </div>

      <button
        type="button"
        className="btn btn-sm mono"
        style={{ padding: '4px 8px', fontSize: 10.5 }}
        onClick={() => {
          const next = lang === 'en-IN' ? 'hi-IN' : 'en-IN';
          onLangChange(next);
          langRef.current = next;
        }}
      >
        {lang === 'en-IN' ? 'EN-IN' : 'HI-IN'}
      </button>

      <button type="button" className="btn btn-danger btn-sm" onClick={onClose}>
        <PhoneOff size={13} /> End
      </button>
    </div>
  );
};
