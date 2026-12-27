import React, { useEffect, useState } from 'react';
import { Clock, CloudRain, Plus, Sparkles, Star, X } from 'lucide-react';
import * as api from '../api/client';
import type { Dish, WeatherCondition, WeatherSuggestionsResponse } from '../types';
import { DishImage } from './DishImage';

interface WeatherSuggestionsDrawerProps {
  token: string;
  userCity: string;
  onClose: () => void;
  onAddDish: (dish: Dish) => Promise<void>;
  onAskGenie: (prompt: string) => void;
}

const CONDITIONS: Array<{ value: WeatherCondition; label: string }> = [
  { value: 'auto', label: 'Auto (IST)' },
  { value: 'rainy', label: '🌧️ Rainy' },
  { value: 'hot', label: '☀️ Hot' },
  { value: 'cold', label: '❄️ Cold' },
  { value: 'pleasant', label: '🌤️ Pleasant' },
];

export const WeatherSuggestionsDrawer: React.FC<WeatherSuggestionsDrawerProps> = ({
  token,
  userCity,
  onClose,
  onAddDish,
  onAskGenie,
}) => {
  const [condition, setCondition] = useState<WeatherCondition>('auto');
  const [data, setData] = useState<WeatherSuggestionsResponse | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api
      .getWeatherSuggestions(token, condition, userCity, 6)
      .then((res) => {
        if (alive) setData(res);
      })
      .catch(() => {
        if (alive) setData(null);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [token, condition, userCity]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ maxWidth: 660, maxHeight: '84vh', overflow: 'hidden', display: 'flex', flexDirection: 'column' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <CloudRain size={18} color="#38bdf8" />
            <h3 style={{ margin: 0, fontSize: 16 }}>Weather-Based Picks · {userCity}</h3>
          </div>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div style={{ padding: '12px 18px 18px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {CONDITIONS.map((c) => (
              <button
                key={c.value}
                type="button"
                className={`btn btn-sm ${condition === c.value ? 'btn-primary' : ''}`}
                style={{ borderRadius: 999 }}
                onClick={() => setCondition(c.value)}
              >
                {c.label}
              </button>
            ))}
          </div>

          {loading ? (
            <div style={{ fontSize: 12.5, color: 'var(--text-muted)', padding: '18px 0' }}>
              Finding safe weather-matched dishes in {userCity}...
            </div>
          ) : data ? (
            <>
              <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '10px 12px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div>
                  <strong style={{ fontSize: 13.5 }}>
                    {data.emoji} {data.label} · {data.temp_c}°C
                  </strong>
                  <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>{data.headline}</div>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    onAskGenie(`Suggest safe ${data.condition} weather comfort food in ${userCity} matching my diet and budget.`);
                    onClose();
                  }}
                >
                  <Sparkles size={12} /> Ask Genie
                </button>
              </div>

              {data.suggestions.length === 0 ? (
                <div style={{ fontSize: 12.5, color: 'var(--text-dim)' }}>
                  No dishes matched your current diet, allergens, and budget in {userCity}.
                </div>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 8 }}>
                  {data.suggestions.map((s) => (
                    <div key={s.dish_id} className="cart-item" style={{ padding: 10, gap: 6, overflow: 'hidden' }}>
                      <DishImage
                        src={s.image_url}
                        alt={s.name}
                        style={{
                          width: 'calc(100% + 20px)',
                          height: 110,
                          margin: '-10px -10px 4px -10px',
                          borderBottom: '1px solid var(--border)',
                        }}
                      />
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 6 }}>
                        <div>
                          <div style={{ fontSize: 13, fontWeight: 700 }}>{s.name}</div>
                          <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                            {s.restaurant_name} · {s.cuisine}
                          </div>
                        </div>
                        <strong style={{ fontSize: 13 }}>₹{s.price}</strong>
                      </div>
                      <div style={{ fontSize: 11, color: '#7dd3fc' }}>{s.weather_reason}</div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11 }}>
                        <span className="mono" style={{ color: 'var(--text-dim)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                          {s.dish_id} · <Star size={10} /> {s.rating} · <Clock size={10} /> {s.eta_minutes}m
                        </span>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          style={{ padding: '2px 8px', fontSize: 11 }}
                          onClick={() =>
                            onAddDish({
                              ...s,
                              eta_minutes: s.eta_minutes,
                              is_safe_for_user: true,
                              safety_issues: [],
                            })
                          }
                        >
                          <Plus size={11} /> Add
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="error-banner">Could not load weather suggestions.</div>
          )}
        </div>
      </div>
    </div>
  );
};
