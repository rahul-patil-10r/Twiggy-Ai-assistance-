import React, { useMemo } from 'react';

interface ChristmasCelebrationBgProps {
  variant?: 'app' | 'auth';
  burstKey?: number;
}

const LIGHT_COLORS = ['#EF4444', '#FACC15', '#22C55E', '#38BDF8', '#FB7185', '#FDE047'];

const XMAS_MARQUEE_ROWS = [
  {
    items: ['🎄', '🎁', '🍔', '⛄', '🍕', '🔔', '🎅', '🍟', '🍬', '🧦'],
    top: '18%',
    durationSec: 46,
    direction: 'ltr' as const,
    sizePx: 28,
    opacity: 0.22,
  },
  {
    items: ['🎁', '🍕', '❄️', '🎄', '🔔', '🍔', '⭐', '🧁', '🦌', '🍪'],
    top: '52%',
    durationSec: 54,
    direction: 'rtl' as const,
    sizePx: 26,
    opacity: 0.18,
    delaySec: -10,
  },
  {
    items: ['🎄', '✨', '🍟', '⛄', '🎁', '🍕', '🔔', '🍔', '🍬', '🥂'],
    top: '83%',
    durationSec: 50,
    direction: 'ltr' as const,
    sizePx: 30,
    opacity: 0.2,
    delaySec: -18,
  },
];

const CONFETTI_GLYPHS = ['✨', '❄️', '⭐', '🎄', '🎁', '🎉', '🔴', '🟢', '🟡'];

export const ChristmasCelebrationBg: React.FC<ChristmasCelebrationBgProps> = ({
  variant = 'app',
  burstKey = 0,
}) => {
  const snowflakes = useMemo(
    () =>
      Array.from({ length: 32 }, (_, i) => ({
        id: i,
        left: `${(i * 3.17 + ((i * 7) % 5)) % 100}%`,
        size: 8 + ((i * 5) % 14),
        duration: 7 + ((i * 3) % 9),
        delay: -((i * 1.37) % 12),
        sway: 14 + ((i * 11) % 32),
        opacity: 0.35 + ((i * 7) % 55) / 100,
        glyph: i % 3 === 0 ? '❄' : i % 3 === 1 ? '❅' : '•',
      })),
    [],
  );

  const stars = useMemo(
    () =>
      Array.from({ length: 28 }, (_, i) => ({
        id: i,
        left: `${(i * 13.7 + 4) % 98}%`,
        top: `${(i * 9.3 + 5) % 58}%`,
        size: 2 + (i % 3),
        duration: 1.8 + ((i * 0.45) % 2.4),
        delay: -((i * 0.6) % 3),
      })),
    [],
  );

  const confetti = useMemo(
    () =>
      Array.from({ length: 24 }, (_, i) => ({
        id: i,
        left: `${8 + ((i * 3.85) % 84)}%`,
        delay: (i % 6) * 0.08,
        driftX: ((i % 2 === 0 ? 1 : -1) * (18 + ((i * 13) % 70))),
        glyph: CONFETTI_GLYPHS[i % CONFETTI_GLYPHS.length],
        size: 16 + (i % 3) * 5,
      })),
    [],
  );

  const bulbs = useMemo(
    () =>
      Array.from({ length: 22 }, (_, i) => ({
        id: i,
        color: LIGHT_COLORS[i % LIGHT_COLORS.length],
        delay: (i % 5) * 0.32,
      })),
    [],
  );

  return (
    <div className={`xmas-celebration-bg ${variant}`} aria-hidden="true">
      {/* Subtle animated midnight aurora glow */}
      <div className="xmas-aurora" />

      {/* Twinkling sky stars */}
      <div className="xmas-stars">
        {stars.map((s) => (
          <span
            key={s.id}
            className="xmas-star"
            style={{
              left: s.left,
              top: s.top,
              width: `${s.size}px`,
              height: `${s.size}px`,
              animationDuration: `${s.duration}s`,
              animationDelay: `${s.delay}s`,
            }}
          />
        ))}
      </div>

      {/* String of twinkling Christmas fairy lights across the top edge */}
      <div className="xmas-lights-bar">
        <div className="xmas-wire" />
        <div className="xmas-bulbs">
          {bulbs.map((b) => (
            <span
              key={b.id}
              className="xmas-bulb"
              style={{
                backgroundColor: b.color,
                boxShadow: `0 0 10px 2px ${b.color}, 0 0 22px 4px ${b.color}66`,
                animationDelay: `${b.delay}s`,
              }}
            />
          ))}
        </div>
      </div>

      {/* Santa sleigh gliding horizontally across the starry night sky */}
      <div className="xmas-sleigh">
        <span className="xmas-sleigh-trail">✨ • ✨</span>
        <span className="xmas-sleigh-emoji">🛷🎅</span>
        <span className="xmas-sleigh-deer">🦌🦌</span>
      </div>

      {/* Horizontal drifting Christmas + Food celebration marquee rows */}
      {XMAS_MARQUEE_ROWS.map((row, rowIdx) => (
        <div
          key={rowIdx}
          className={`food-marquee-row ${row.direction}`}
          style={{
            top: row.top,
            fontSize: `${row.sizePx}px`,
            opacity: variant === 'auth' ? row.opacity + 0.1 : row.opacity,
            animationDuration: `${row.durationSec}s`,
            animationDelay: row.delaySec ? `${row.delaySec}s` : undefined,
          }}
        >
          {[0, 1].map((dup) => (
            <div key={dup} className="food-marquee-track">
              {row.items.map((icon, idx) => (
                <span
                  key={`${dup}-${idx}`}
                  className="food-float-icon"
                  style={{
                    animationDuration: `${3.2 + ((idx + rowIdx) % 4) * 0.6}s`,
                    animationDelay: `${-((idx * 0.45) % 3)}s`,
                  }}
                >
                  {icon}
                </span>
              ))}
            </div>
          ))}
        </div>
      ))}

      {/* Falling multi-depth snowfall */}
      <div className="xmas-snowfall">
        {snowflakes.map((f) => (
          <span
            key={f.id}
            className="xmas-snowflake"
            style={
              {
                left: f.left,
                fontSize: `${f.size}px`,
                opacity: f.opacity,
                animationDuration: `${f.duration}s`,
                animationDelay: `${f.delay}s`,
                '--sway-x': `${f.sway}px`,
              } as React.CSSProperties
            }
          >
            {f.glyph}
          </span>
        ))}
      </div>

      {/* One-shot festive confetti / sparkle burst on toggle ON */}
      {burstKey > 0 && (
        <div key={burstKey} className="xmas-confetti-burst">
          {confetti.map((c) => (
            <span
              key={c.id}
              className="xmas-confetti-piece"
              style={
                {
                  left: c.left,
                  fontSize: `${c.size}px`,
                  animationDelay: `${c.delay}s`,
                  '--drift-x': `${c.driftX}px`,
                } as React.CSSProperties
              }
            >
              {c.glyph}
            </span>
          ))}
        </div>
      )}
    </div>
  );
};
