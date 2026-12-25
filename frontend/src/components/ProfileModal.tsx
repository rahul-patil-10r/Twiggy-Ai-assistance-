import React, { useState } from 'react';
import { Save, ShieldCheck, X } from 'lucide-react';
import * as api from '../api/client';
import { ALLERGENS, DIET_OPTIONS } from '../data/cities';
import type { Diet, UserProfile } from '../types';
import { LocationPicker } from './LocationPicker';

interface ProfileModalProps {
  token: string;
  profile: UserProfile;
  onClose: () => void;
  onSaved: (updated: UserProfile) => void;
}

export const ProfileModal: React.FC<ProfileModalProps> = ({
  token,
  profile,
  onClose,
  onSaved,
}) => {
  const [fullName, setFullName] = useState(profile.full_name ?? '');
  const [diet, setDiet] = useState<Diet>(profile.diet);
  const [allergens, setAllergens] = useState<string[]>(profile.allergens ?? []);
  const [budget, setBudget] = useState<string>(
    profile.default_budget ? String(profile.default_budget) : '',
  );
  const [location, setLocation] = useState({
    city: profile.city,
    address_text: profile.address_text,
    lat: profile.lat,
    lng: profile.lng,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAllergen = (a: string) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : null;
      const updated = await api.updateProfile(token, {
        full_name: fullName.trim() || null,
        diet,
        allergens,
        default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
        city: location.city,
        address_text: location.address_text.trim() || `${location.city} Center`,
        lat: location.lat,
        lng: location.lng,
      });
      onSaved(updated);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update profile.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <div>
            <h3 style={{ margin: 0, fontSize: 18 }}>Profile, Safety & Location</h3>
            <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
              Changes take effect immediately across Genie, REST, and <span className="mono">/mcp</span> guardrails.
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="grid-2">
            <div className="field">
              <label>Full Name</label>
              <input
                className="input"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Your name"
              />
            </div>
            <div className="field">
              <label>Default Budget (₹)</label>
              <input
                className="input"
                type="number"
                min={50}
                max={50000}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                placeholder="Optional"
              />
            </div>
          </div>

          <div className="field">
            <label>Dietary Floor (cannot be loosened by restaurant text or prompts)</label>
            <div className="grid-2" style={{ gap: 8 }}>
              {DIET_OPTIONS.map((opt) => (
                <button
                  type="button"
                  key={opt.value}
                  onClick={() => setDiet(opt.value)}
                  className="btn"
                  style={{
                    justifyContent: 'flex-start',
                    flexDirection: 'column',
                    alignItems: 'flex-start',
                    padding: '9px 11px',
                    background: diet === opt.value ? 'var(--accent-soft)' : 'var(--bg-input)',
                    borderColor: diet === opt.value ? 'var(--accent)' : 'var(--border-strong)',
                  }}
                >
                  <span style={{ fontSize: 13, fontWeight: 700 }}>{opt.label}</span>
                  <span style={{ fontSize: 11, fontWeight: 400, color: 'var(--text-muted)' }}>
                    {opt.desc}
                  </span>
                </button>
              ))}
            </div>
          </div>

          <div className="field">
            <label>Blocked Allergens ({allergens.length} active)</label>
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
            showSecurityNote
          />

          {error && <div className="error-banner">{error}</div>}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <Save size={14} />
              {saving ? 'Saving...' : 'Save via PATCH /api/profile'}
            </button>
          </div>
        </form>

        <div className="info-banner" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <ShieldCheck size={15} />
          Delivery address & coordinates are read strictly from your DB profile on every <span className="mono">place_order</span> call.
        </div>
      </div>
    </div>
  );
};
