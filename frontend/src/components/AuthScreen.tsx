import React, { useState } from 'react';
import * as api from '../api/client';
import { ALLERGENS, CITIES, DIET_OPTIONS } from '../data/cities';
import type { AuthResponse, Diet } from '../types';
import { GenieMascot } from './GenieMascot';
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
  const [allergens, setAllergens] = useState<string[]>([]);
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

  const formatAllergen = (a: string) =>
    a
      .split('_')
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
      .join(' ');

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
      setError(err instanceof Error ? err.message : 'Something went wrong. Please try again.');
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
          {christmasNight ? '☀️ Day' : '🎄 Xmas'}
        </button>
      )}
      <div className="auth-card">
        <div className="auth-header">
          <GenieMascot size={54} />
          <h1 className="auth-title">Welcome to Twiggy Genie</h1>
          <p className="auth-subtitle">Your personal food ordering assistant.</p>
        </div>

        <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={`auth-tab ${mode === 'login' ? 'active' : ''}`}
            onClick={() => {
              setMode('login');
              setError(null);
            }}
          >
            Login
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'signup'}
            className={`auth-tab ${mode === 'signup' ? 'active' : ''}`}
            onClick={() => {
              setMode('signup');
              setError(null);
            }}
          >
            Sign up
          </button>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {mode === 'signup' && (
            <div className="field">
              <label htmlFor="auth-name">Full name</label>
              <input
                id="auth-name"
                className="input"
                type="text"
                placeholder="Your name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
            </div>
          )}

          <div className="field">
            <label htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              className="input"
              type="email"
              required
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div className="field">
            <label htmlFor="auth-password">
              Password{mode === 'signup' ? ' (min 8 characters)' : ''}
            </label>
            <input
              id="auth-password"
              className="input"
              type="password"
              required
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              minLength={mode === 'signup' ? 8 : 1}
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          {mode === 'signup' && (
            <>
              <div className="field">
                <label>Diet preference</label>
                <div className="chip-grid-4">
                  {DIET_OPTIONS.map((opt) => (
                    <button
                      type="button"
                      key={opt.value}
                      onClick={() => setDiet(opt.value)}
                      className={`choice-chip ${diet === opt.value ? 'selected' : ''}`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="field">
                <label>Allergens</label>
                <div className="allergen-grid">
                  {ALLERGENS.map((a) => (
                    <button
                      type="button"
                      key={a}
                      className={`allergen-chip ${allergens.includes(a) ? 'selected' : ''}`}
                      onClick={() => toggleAllergen(a)}
                    >
                      {formatAllergen(a)}
                    </button>
                  ))}
                </div>
              </div>

              <div className="field">
                <label htmlFor="auth-budget">Default budget (₹)</label>
                <input
                  id="auth-budget"
                  className="input"
                  type="number"
                  min={50}
                  max={50000}
                  placeholder="500"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </div>

              <LocationPicker
                city={location.city}
                addressText={location.address_text}
                lat={location.lat}
                lng={location.lng}
                onChange={setLocation}
              />
            </>
          )}

          {error && <div className="error-banner">{error}</div>}

          <button type="submit" className="btn btn-primary auth-submit-btn" disabled={loading}>
            {loading ? 'Please wait...' : mode === 'login' ? 'Login' : 'Create account'}
          </button>
        </form>

        <div className="auth-switch">
          {mode === 'login' ? (
            <>
              New here?{' '}
              <button
                type="button"
                className="link-btn"
                onClick={() => {
                  setMode('signup');
                  setError(null);
                }}
              >
                Sign up
              </button>
            </>
          ) : (
            <>
              Already have an account?{' '}
              <button
                type="button"
                className="link-btn"
                onClick={() => {
                  setMode('login');
                  setError(null);
                }}
              >
                Login
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
