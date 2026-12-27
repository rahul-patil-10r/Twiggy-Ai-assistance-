import React from 'react';

interface FoodRow {
  items: string[];
  top: string;
  durationSec: number;
  direction: 'ltr' | 'rtl';
  sizePx: number;
  opacity: number;
  delaySec?: number;
}

const FOOD_ROWS: FoodRow[] = [
  {
    items: ['🍔', '🍕', '🍟', '🌮', '🍜', '🥟', '🥪', '🍩', '🍔', '🍕'],
    top: '8%',
    durationSec: 42,
    direction: 'ltr',
    sizePx: 30,
    opacity: 0.16,
  },
  {
    items: ['🍕', '🍛', '🧁', '🌯', '🍔', '🍦', '🥤', '🍲', '🍕', '🍟'],
    top: '31%',
    durationSec: 52,
    direction: 'rtl',
    sizePx: 26,
    opacity: 0.13,
    delaySec: -8,
  },
  {
    items: ['🍟', '🍔', '🍜', '🥗', '🍕', '🌮', '🧋', '🍛', '🍔', '🧁'],
    top: '57%',
    durationSec: 46,
    direction: 'ltr',
    sizePx: 32,
    opacity: 0.15,
    delaySec: -14,
  },
  {
    items: ['🌮', '🍕', '🍦', '🍔', '🥟', '🍕', '🍟', '🍩', '🌯', '🍔'],
    top: '82%',
    durationSec: 58,
    direction: 'rtl',
    sizePx: 28,
    opacity: 0.14,
    delaySec: -21,
  },
];

interface FloatingFoodBgProps {
  variant?: 'app' | 'auth';
}

export const FloatingFoodBg: React.FC<FloatingFoodBgProps> = ({ variant = 'app' }) => (
  <div className={`floating-food-bg ${variant}`} aria-hidden="true">
    {FOOD_ROWS.map((row, rowIdx) => (
      <div
        key={rowIdx}
        className={`food-marquee-row ${row.direction}`}
        style={{
          top: row.top,
          fontSize: `${row.sizePx}px`,
          opacity: variant === 'auth' ? row.opacity + 0.08 : row.opacity,
          animationDuration: `${row.durationSec}s`,
          animationDelay: row.delaySec ? `${row.delaySec}s` : undefined,
        }}
      >
        {/* Duplicate track once for seamless infinite horizontal scrolling */}
        {[0, 1].map((dup) => (
          <div key={dup} className="food-marquee-track">
            {row.items.map((icon, idx) => (
              <span
                key={`${dup}-${idx}`}
                className="food-float-icon"
                style={{
                  animationDuration: `${3.6 + ((idx + rowIdx) % 4) * 0.65}s`,
                  animationDelay: `${-((idx * 0.55) % 3)}s`,
                }}
              >
                {icon}
              </span>
            ))}
          </div>
        ))}
      </div>
    ))}
  </div>
);
