import React, { useState } from 'react';
import { LogOut, Save, X } from 'lucide-react';
import * as api from '../api/client';
import { ALLERGENS, DIET_OPTIONS } from '../data/cities';
import type { Diet, UserProfile } from '../types';
import { LocationPicker } from './LocationPicker';

interface ProfileModalProps {
  token: string;
  profile: UserProfile;
  email?: string | null;
  onClose: () => void;
  onSaved: (updated: UserProfile) => void;
  onLogout: () => void;
}

const formatAllergen = (a: string) =>
  a
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');

export const ProfileModal: React.FC<ProfileModalProps> = ({
  token,
  profile,
  email,
  onClose,
  onSaved,
  onLogout,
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
  const [confirmLogout, setConfirmLogout] = useState(false);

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
      <div
        className="modal-card profile-modal-card"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Profile settings"
      >
        <div className="modal-header-sticky">
          <h3 className="modal-title">Profile</h3>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            onClick={onClose}
            aria-label="Close profile"
          >
            <X size={20} />
          </button>
        </div>

        <form onSubmit={handleSave} className="profile-form">
          {/* Personal Information */}
          <section className="profile-section">
            <h4 className="profile-section-title">Personal Information</h4>
            <div className="grid-2">
              <div className="field">
                <label htmlFor="prof-name">Full name</label>
                <input
                  id="prof-name"
                  className="input"
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Your name"
                />
              </div>
              {email ? (
                <div className="field">
                  <label htmlFor="prof-email">Email</label>
                  <input
                    id="prof-email"
                    className="input input-readonly"
                    type="email"
                    value={email}
                    readOnly
                  />
                </div>
              ) : (
                <div className="field">
                  <label htmlFor="prof-budget-top">Default budget (₹)</label>
                  <input
                    id="prof-budget-top"
                    className="input"
                    type="number"
                    min={50}
                    max={50000}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    placeholder="500"
                  />
                </div>
              )}
            </div>
          </section>

          {/* Food Preferences */}
          <section className="profile-section">
            <h4 className="profile-section-title">Food Preferences</h4>
            <div className="field">
              <label>Diet</label>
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

            {email && (
              <div className="field" style={{ maxWidth: 220 }}>
                <label htmlFor="prof-budget">Default budget (₹)</label>
                <input
                  id="prof-budget"
                  className="input"
                  type="number"
                  min={50}
                  max={50000}
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  placeholder="500"
                />
              </div>
            )}
          </section>

          {/* Location */}
          <section className="profile-section">
            <LocationPicker
              city={location.city}
              addressText={location.address_text}
              lat={location.lat}
              lng={location.lng}
              onChange={setLocation}
            />
          </section>

          {error && <div className="error-banner">{error}</div>}

          <div className="profile-save-row">
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <Save size={15} />
              {saving ? 'Saving...' : 'Save changes'}
            </button>
          </div>
        </form>

        {/* Logout at the bottom with confirmation */}
        <div className="profile-logout-section">
          {confirmLogout ? (
            <div className="logout-confirm-box">
              <span>Log out of Twiggy Genie?</span>
              <div className="logout-confirm-actions">
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setConfirmLogout(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  onClick={onLogout}
                >
                  <LogOut size={14} /> Log out
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              className="btn profile-logout-btn"
              onClick={() => setConfirmLogout(true)}
            >
              <LogOut size={16} /> Log out
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
