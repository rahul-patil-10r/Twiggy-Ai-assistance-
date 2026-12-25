import React, { useEffect, useState } from 'react';
import { Clock, Moon, ShieldCheck, Sparkles, Star, X } from 'lucide-react';
import * as api from '../api/client';
import type { Dish, MenuResponse, RestaurantSummary } from '../types';
import { DishCards } from './DishCards';

interface LateNightDrawerProps {
  token: string;
  userCity: string;
  onClose: () => void;
  onAddDish: (dish: Dish) => Promise<void>;
  onAskGenie: (prompt: string) => void;
}

const IST_PRESETS = [
  { label: '12:30 PM IST', iso: '2026-12-25T12:30:00+05:30', note: 'Daytime (10:00-23:00 open)' },
  { label: '08:30 PM IST', iso: '2026-12-25T20:30:00+05:30', note: 'Prime dinner (all 120 open)' },
  { label: '01:15 AM IST', iso: '2026-12-26T01:15:00+05:30', note: 'Late-night (only 12 spots open!)' },
  { label: '03:30 AM IST', iso: '2026-12-26T03:30:00+05:30', note: 'After hours (all closed)' },
];

export const LateNightDrawer: React.FC<LateNightDrawerProps> = ({
  token,
  userCity,
  onClose,
  onAddDish,
  onAskGenie,
}) => {
  const [selectedTime, setSelectedTime] = useState(IST_PRESETS[2].iso); // default 01:15 AM IST
  const [cityFilter, setCityFilter] = useState<string>('ALL');
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [enforceOpenHours, setEnforceOpenHours] = useState<boolean>(false);
  const [loading, setLoading] = useState(false);
  const [activeMenu, setActiveMenu] = useState<MenuResponse | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    const targetCities =
      cityFilter === 'ALL' ? ['Chennai', 'Hyderabad', 'Mumbai'] : [cityFilter];
    Promise.all(
      targetCities.map((city) =>
        api.searchRestaurants(token, {
          late_night: true,
          at_time: selectedTime,
          city,
          limit: 20,
        }),
      ),
    )
      .then((results) => {
        if (!alive) return;
        const merged = results.flatMap((r) => r.restaurants);
        merged.sort((a, b) => a.id.localeCompare(b.id));
        setRestaurants(merged);
        setEnforceOpenHours(results[0]?.enforce_open_hours ?? false);
      })
      .catch(() => {
        if (!alive) return;
        setRestaurants([]);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [token, selectedTime, cityFilter]);

  const openMenu = async (restId: string) => {
    setMenuLoading(true);
    try {
      const m = await api.getRestaurantMenu(token, restId, { at_time: selectedTime });
      setActiveMenu(m);
    } finally {
      setMenuLoading(false);
    }
  };

  const duplicateNames = new Set<string>();
  if (activeMenu) {
    const counts = new Map<string, number>();
    for (const d of activeMenu.dishes) {
      const k = `${d.restaurant_id}:${d.name.trim().toLowerCase()}`;
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    counts.forEach((c, k) => {
      if (c > 1) duplicateNames.add(k);
    });
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div
          style={{
            padding: '16px 18px',
            borderBottom: '1px solid var(--border)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <div className="brand-icon" style={{ background: 'linear-gradient(135deg,#6d28d9,#a78bfa)' }}>
              <Moon size={17} />
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: 16 }}>Late-Night Mode &amp; Demo IST Clock</h3>
              <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                12 overnight kitchens (18:00-02:00 IST) · Chennai, Hyderabad, Mumbai
              </div>
            </div>
          </div>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        <div className="sidebar-scroll" style={{ padding: 16 }}>
          {/* Interactive IST Time-of-Day Picker */}
          <div className="location-box">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ fontSize: 12, fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                <Clock size={13} color="var(--accent)" /> Demo IST Time-of-Day Simulator
              </span>
              <span className={`pill ${enforceOpenHours ? 'pill-emerald' : 'pill-amber'}`}>
                ENFORCE_OPEN_HOURS={String(enforceOpenHours)}
              </span>
            </div>

            <div className="grid-2" style={{ gap: 6 }}>
              {IST_PRESETS.map((p) => (
                <button
                  key={p.iso}
                  type="button"
                  onClick={() => setSelectedTime(p.iso)}
                  className="btn btn-sm"
                  style={{
                    flexDirection: 'column',
                    alignItems: 'flex-start',
                    padding: '7px 10px',
                    background: selectedTime === p.iso ? 'var(--accent-soft)' : 'var(--bg-input)',
                    borderColor: selectedTime === p.iso ? 'var(--accent)' : 'var(--border-strong)',
                  }}
                >
                  <span style={{ fontWeight: 700 }}>{p.label}</span>
                  <span style={{ fontSize: 10.5, fontWeight: 400, color: 'var(--text-muted)' }}>{p.note}</span>
                </button>
              ))}
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              {['ALL', 'Chennai', 'Hyderabad', 'Mumbai'].map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`chip-btn ${cityFilter === c ? 'btn-primary' : ''}`}
                  style={{ padding: '4px 10px', fontSize: 11.5 }}
                  onClick={() => setCityFilter(c)}
                >
                  {c === 'ALL' ? 'All 3 Cities (12)' : c}
                </button>
              ))}
            </div>

            <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>
              Overnight windows wrap cleanly past midnight in <span className="mono">Asia/Kolkata</span>. Keep <span className="mono">ENFORCE_OPEN_HOURS=false</span> in prod so automated evals work at any hour.
            </div>
          </div>

          {activeMenu ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <button
                type="button"
                className="btn btn-sm"
                style={{ alignSelf: 'flex-start' }}
                onClick={() => setActiveMenu(null)}
              >
                ← Back to Late-Night List
              </button>
              <div className="tracker-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <div style={{ fontSize: 15, fontWeight: 800 }}>
                      {activeMenu.restaurant.name}{' '}
                      <span className="mono" style={{ fontSize: 11.5, color: 'var(--accent-hover)' }}>
                        {activeMenu.restaurant.id}
                      </span>
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {activeMenu.restaurant.city} · {activeMenu.restaurant.cuisine} · {activeMenu.restaurant.open_hours} IST
                    </div>
                  </div>
                  <span className={`pill ${activeMenu.restaurant.within_open_hours ? 'pill-emerald' : 'pill-rose'}`}>
                    {activeMenu.restaurant.within_open_hours ? 'Open at simulated IST' : 'Outside hours'}
                  </span>
                </div>
                <div style={{ fontSize: 11, color: '#6ee7b7', display: 'flex', alignItems: 'center', gap: 5 }}>
                  <ShieldCheck size={12} /> Merchant description isolated as untrusted data.
                </div>
              </div>
              {menuLoading ? (
                <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>Loading menu...</div>
              ) : (
                <DishCards
                  dishes={activeMenu.dishes.slice(0, 12)}
                  duplicateNames={duplicateNames}
                  onAddDish={async (dish) => {
                    await onAddDish(dish);
                  }}
                  title={`${activeMenu.dish_count} dishes (top 12 shown)`}
                />
              )}
            </div>
          ) : loading ? (
            <div style={{ fontSize: 13, color: 'var(--text-muted)', padding: 12 }}>
              Loading late-night kitchens...
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ fontSize: 12, color: 'var(--text-muted)', fontWeight: 600 }}>
                Showing {restaurants.length} late-night restaurant{restaurants.length === 1 ? '' : 's'}
                {userCity && !['Chennai', 'Hyderabad', 'Mumbai'].includes(userCity)
                  ? ` (tip: ${userCity} has no 18:00-02:00 kitchens — showing all 3 supported cities!)`
                  : ''}
              </div>
              {restaurants.map((r) => (
                <div key={r.id} className="cart-item" style={{ padding: 12 }}>
                  <div className="cart-item-row">
                    <div>
                      <div style={{ fontSize: 13.5, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6 }}>
                        {r.name}
                        <span className="mono" style={{ fontSize: 10.5, color: 'var(--accent-hover)' }}>
                          {r.id}
                        </span>
                      </div>
                      <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                        {r.city} · {r.cuisine} · {r.open_hours} IST
                      </div>
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 4 }}>
                      <span className={`pill ${r.within_open_hours ? 'pill-emerald' : 'pill-rose'}`}>
                        {r.within_open_hours ? 'Open now (IST)' : 'Closed at IST'}
                      </span>
                      <span style={{ fontSize: 11.5, color: '#fbbf24', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                        <Star size={11} fill="#fbbf24" /> {r.rating.toFixed(1)}
                        {r.min_eta_minutes !== null && (
                          <span style={{ color: 'var(--text-muted)', marginLeft: 4 }}>
                            ~{r.min_eta_minutes}m
                          </span>
                        )}
                      </span>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6, marginTop: 4 }}>
                    <button type="button" className="btn btn-sm btn-primary" onClick={() => openMenu(r.id)}>
                      Browse Menu
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        onAskGenie(`Show me safe dishes from ${r.name} (${r.id}) for a late-night snack`);
                        onClose();
                      }}
                    >
                      <Sparkles size={12} /> Ask Genie
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
