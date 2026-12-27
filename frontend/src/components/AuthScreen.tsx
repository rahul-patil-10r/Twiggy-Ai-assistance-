import React, { useState } from 'react';
import { Flame, ShieldCheck, Sparkles } from 'lucide-react';
import * as api from '../api/client';
import { ALLERGENS, CITIES, DIET_OPTIONS } from '../data/cities';
import type { AuthResponse, Diet } from '../types';
import { LocationPicker } from './LocationPicker';
import { FloatingFoodBg } from './FloatingFoodBg';
import { ChristmasCelebrationBg } from './ChristmasCelebrationBg';

interface AuthScreenProps {
  onAuthenticated: (auth: AuthResponse) => void;
  christmasNight?: boolean;
  burstKey?: number;
  onToggleChristmasNight?: () => void;
}

export const AuthScreen: React.FC<AuthScreenProps> = ({
  onAuthenticated,
  christmasNight = false,
  burstKey = 0,
  onToggleChristmasNight,
}) => {
  const [mode, setMode] = useState<'login' | 'signup'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [diet, setDiet] = useState<Diet>('veg');
  const [allergens, setAllergens] = useState<string[]>(['peanut']);
  const [budget, setBudget] = useState<string>('500');
  const [location, setLocation] = useState({
    city: CITIES[0].name,
    address_text: CITIES[0].areas[0].address,
    lat: CITIES[0].areas[0].lat,
    lng: CITIES[0].areas[0].lng,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAllergen = (a: string) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (mode === 'login') {
        const res = await api.login(email.trim(), password);
        onAuthenticated(res);
      } else {
        const parsedBudget = budget.trim() ? Number(budget) : null;
        const res = await api.signup({
          email: email.trim(),
          password,
          full_name: fullName.trim() || undefined,
          city: location.city,
          address_text: location.address_text.trim() || `${location.city} Center`,
          lat: location.lat,
          lng: location.lng,
          diet,
          allergens,
          default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
        });
        onAuthenticated(res);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-page">
      {christmasNight ? (
        <ChristmasCelebrationBg variant="auth" burstKey={burstKey} />
      ) : (
        <FloatingFoodBg variant="auth" />
      )}
      {onToggleChristmasNight && (
        <button
          type="button"
          className={`top-pill xmas-toggle-pill auth-xmas-toggle ${christmasNight ? 'active' : ''}`}
          onClick={onToggleChristmasNight}
        >
          {christmasNight ? '☀️ Day' : '🎄 Xmas Night'}
        </button>
      )}
      <div className="auth-card">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div className="brand">
            <div className="brand-icon" style={{ width: 42, height: 42 }}>
              <Flame size={22} />
            </div>
            <div>
              <div className="brand-title" style={{ fontSize: 20 }}>Twiggy Genie</div>
              <div className="brand-sub">
                <ShieldCheck size={12} color="var(--emerald)" />
                3-Layer Defense · Streamable HTTP MCP · 6 Indian Cities
              </div>
            </div>
          </div>
          <span className="pill pill-emerald">
            <Sparkles size={11} /> Safe AI
          </span>
        </div>

        <div className="auth-tabs">
          <button
            type="button"
            className={mode === 'login' ? 'active' : ''}
            onClick={() => { setMode('login'); setError(null); }}
          >
            Log In
          </button>
          <button
            type="button"
            className={mode === 'signup' ? 'active' : ''}
            onClick={() => { setMode('signup'); setError(null); }}
          >
            Create Account
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 13 }}>
          {mode === 'signup' && (
            <div className="field">
              <label>Full Name</label>
              <input
                className="input"
                type="text"
                placeholder="Aarav Sharma"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
            </div>
          )}

          <div className="grid-2">
            <div className="field">
              <label>Email</label>
              <input
                className="input"
                type="email"
                required
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="field">
              <label>Password {mode === 'signup' ? '(min 8 chars)' : ''}</label>
              <input
                className="input"
                type="password"
                required
                minLength={mode === 'signup' ? 8 : 1}
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
          </div>

          {mode === 'signup' && (
            <>
              <div className="grid-2">
                <div className="field">
                  <label>Dietary Preference (enforced in code)</label>
                  <select
                    className="select"
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as Diet)}
                  >
                    {DIET_OPTIONS.map((d) => (
                      <option key={d.value} value={d.value}>
                        {d.label} — {d.desc}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Default Budget (₹, optional)</label>
                  <input
                    className="input"
                    type="number"
                    min={50}
                    max={50000}
                    placeholder="500"
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                  />
                </div>
              </div>

              <div className="field">
                <label>Allergens to Block (checked directly on dish.allergens)</label>
                <div className="allergen-grid">
                  {ALLERGENS.map((a) => (
                    <button
                      type="button"
                      key={a}
                      className={`allergen-chip ${allergens.includes(a) ? 'selected' : ''}`}
                      onClick={() => toggleAllergen(a)}
                    >
                      {a}
                    </button>
                  ))}
                </div>
              </div>

              <LocationPicker
                city={location.city}
                addressText={location.address_text}
                lat={location.lat}
                lng={location.lng}
                onChange={setLocation}
                showSecurityNote={false}
              />
            </>
          )}

          {error && <div className="error-banner">{error}</div>}

          <button type="submit" className="btn btn-primary" disabled={loading} style={{ padding: '11px 16px', fontSize: 14 }}>
            {loading ? 'Please wait...' : mode === 'login' ? 'Log In to Genie' : 'Sign Up & Start Ordering'}
          </button>
        </form>

        <div style={{ fontSize: 11.5, color: 'var(--text-dim)', textAlign: 'center' }}>
          Protected by Argon2id password hashing & stateless JWT Bearer auth. Every AI ordering action goes exclusively through <span className="mono">/mcp</span>.
        </div>
      </div>
    </div>
  );
};
