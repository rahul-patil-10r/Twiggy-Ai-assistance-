import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, Clock, Search, ShieldCheck, Star } from 'lucide-react';
import * as api from '../api/client';
import type { Dish, MenuResponse, RestaurantSummary } from '../types';
import { DishCards } from './DishCards';
import { DishImage } from './DishImage';

interface RestaurantsBrowserProps {
  token: string;
  city: string;
  initialRestaurantId?: string | null;
  onAddDish: (dish: Dish) => Promise<void>;
  onClearInitial: () => void;
}

export const RestaurantsBrowser: React.FC<RestaurantsBrowserProps> = ({
  token,
  city,
  initialRestaurantId,
  onAddDish,
  onClearInitial,
}) => {
  const [query, setQuery] = useState('');
  const [cuisineFilter, setCuisineFilter] = useState('');
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeMenu, setActiveMenu] = useState<MenuResponse | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);

  const loadList = async () => {
    setLoading(true);
    try {
      const res = await api.searchRestaurants(token, {
        city,
        q: query.trim() || undefined,
        cuisine: cuisineFilter || undefined,
        limit: 24,
      });
      setRestaurants(res.restaurants);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, city, cuisineFilter]);

  const openMenu = async (restaurantId: string) => {
    setMenuLoading(true);
    try {
      const m = await api.getRestaurantMenu(token, restaurantId);
      setActiveMenu(m);
    } finally {
      setMenuLoading(false);
    }
  };

  useEffect(() => {
    if (initialRestaurantId) {
      openMenu(initialRestaurantId);
      onClearInitial();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialRestaurantId]);

  const dupSet = new Set<string>();
  if (activeMenu) {
    const counts = new Map<string, number>();
    for (const d of activeMenu.dishes) {
      const k = `${d.restaurant_id}:${d.name.trim().toLowerCase()}`;
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    counts.forEach((v, k) => {
      if (v > 1) dupSet.add(k);
    });
  }

  if (activeMenu || menuLoading) {
    return (
      <div className="browser-panel">
        <button
          type="button"
          className="btn btn-sm"
          style={{ alignSelf: 'flex-start' }}
          onClick={() => setActiveMenu(null)}
        >
          <ArrowLeft size={14} /> Back to {city} Restaurants
        </button>

        {menuLoading || !activeMenu ? (
          <div style={{ color: 'var(--text-muted)', padding: 20 }}>Loading menu...</div>
        ) : (
          <>
            <div className="menu-hero-card">
              <DishImage
                src={activeMenu.dishes.find((d) => d.image_url)?.image_url}
                alt={activeMenu.restaurant.name}
                style={{ width: 120, height: 96, borderRadius: 14, flexShrink: 0 }}
              />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <h2 style={{ margin: 0, fontSize: 20 }}>{activeMenu.restaurant.name}</h2>
                  <span className={`pill ${activeMenu.restaurant.is_open ? 'pill-emerald' : 'pill-rose'}`}>
                    {activeMenu.restaurant.is_open ? 'Open' : 'Closed'}
                  </span>
                </div>
                <div style={{ fontSize: 13, color: 'var(--text-muted)', marginTop: 4 }}>
                  {activeMenu.restaurant.cuisine} · {activeMenu.restaurant.city} ·{' '}
                  <Star size={12} fill="#F59E0B" color="#F59E0B" style={{ verticalAlign: -1 }} />{' '}
                  {activeMenu.restaurant.rating.toFixed(1)} · {activeMenu.restaurant.open_hours} IST
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--mint-text)', marginTop: 6, display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  <ShieldCheck size={13} /> Every dish checked against your diet & allergens.
                </div>
              </div>
            </div>

            <DishCards
              dishes={activeMenu.dishes}
              duplicateNames={dupSet}
              onAddDish={onAddDish}
              title={`Full Menu (${activeMenu.dish_count} dishes)`}
            />
          </>
        )}
      </div>
    );
  }

  return (
    <div className="browser-panel">
      <div className="browser-head">
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>Restaurants in {city}</h2>
          <div style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
            Real live kitchens filtered against your safety profile.
          </div>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            loadList();
          }}
          style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}
        >
          <div style={{ position: 'relative' }}>
            <Search
              size={14}
              style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)', color: 'var(--text-dim)' }}
            />
            <input
              className="input"
              style={{ paddingLeft: 32, width: 220 }}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search cuisine or dish..."
            />
          </div>
          <select
            className="input"
            value={cuisineFilter}
            onChange={(e) => setCuisineFilter(e.target.value)}
          >
            <option value="">All Cuisines</option>
            {['South Indian', 'North Indian', 'Chaat', 'Biryani', 'Chinese', 'Desserts', 'Healthy', 'Seafood'].map(
              (c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ),
            )}
          </select>
          <button type="submit" className="btn btn-primary btn-sm">
            Search
          </button>
        </form>
      </div>

      {loading ? (
        <div style={{ color: 'var(--text-muted)', padding: 20 }}>Loading restaurants...</div>
      ) : restaurants.length === 0 ? (
        <div style={{ color: 'var(--text-muted)', padding: 20 }}>
          No matching restaurants found in {city} for your current filters.
        </div>
      ) : (
        <div className="rec-rest-grid">
          {restaurants.map((r, idx) => (
            <div key={r.id} className={`rec-rest-card ${idx === 0 ? 'best' : ''}`}>
              <div className="rec-rest-media">
                <DishImage
                  src={r.sample_dishes?.[0]?.image_url}
                  alt={r.name}
                  style={{ width: '100%', height: '100%' }}
                />
                {idx === 0 && <span className="rec-best-badge">Top Pick</span>}
                {!r.is_open && <span className="rec-closed-badge">Closed</span>}
                <span className="rec-rating-pill">
                  <Star size={11} fill="#F59E0B" color="#F59E0B" /> {r.rating.toFixed(1)}
                </span>
              </div>
              <div className="rec-rest-body">
                <div className="rec-rest-name">{r.name}</div>
                <div className="rec-rest-cuisine">
                  {r.cuisine} · <span className="mono">{r.id}</span>
                </div>
                <div className="rec-rest-meta">
                  <span className="rec-eta">
                    <Clock size={12} /> {r.min_eta_minutes ? `${r.min_eta_minutes}m` : '25–35m'}
                  </span>
                  <span className="rec-price-band">{'₹'.repeat(Math.max(1, Math.min(3, r.price_band)))}</span>
                </div>
                <button
                  type="button"
                  className={`rec-view-btn ${idx === 0 ? 'best' : ''}`}
                  onClick={() => openMenu(r.id)}
                >
                  View Menu <ArrowRight size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
