import React, { useState } from 'react';
import { AlertTriangle, Clock, Plus, ShieldCheck, Sparkles, Star } from 'lucide-react';
import type { Dish } from '../types';
import { DishImage } from './DishImage';

interface DishCardsProps {
  dishes: Dish[];
  duplicateNames: Set<string>;
  onAddDish: (dish: Dish) => Promise<void>;
  title?: string;
}

export const DishCards: React.FC<DishCardsProps> = ({
  dishes,
  duplicateNames,
  onAddDish,
  title,
}) => {
  const [addingId, setAddingId] = useState<string | null>(null);

  if (dishes.length === 0) return null;

  const hasDuplicates = dishes.some((d) =>
    duplicateNames.has(`${d.restaurant_id}:${d.name.trim().toLowerCase()}`),
  );
  const hasSwaps = dishes.some((d) => d.is_safe_swap);

  const handleAdd = async (dish: Dish) => {
    setAddingId(dish.dish_id);
    try {
      await onAddDish(dish);
    } finally {
      setAddingId(null);
    }
  };

  return (
    <div className="dish-cards-wrap">
      <div className="dish-cards-header">
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          {hasSwaps ? (
            <>
              <Sparkles size={13} color="var(--emerald)" /> Safe-Swap Alternatives
            </>
          ) : (
            title ?? 'Exact Dish Options (click to add by dish_id)'
          )}
        </span>
        {hasDuplicates && (
          <span className="pill pill-amber">
            <AlertTriangle size={11} /> Duplicate names — compare dish_id
          </span>
        )}
      </div>

      <div className="dish-cards-grid">
        {dishes.map((dish) => {
          const isDup = duplicateNames.has(
            `${dish.restaurant_id}:${dish.name.trim().toLowerCase()}`,
          );
          const isUnsafe = dish.is_safe_for_user === false;
          const cardClass = [
            'dish-card',
            dish.is_safe_swap ? 'swap' : '',
            isDup ? 'duplicate' : '',
            isUnsafe ? 'unsafe' : '',
          ]
            .filter(Boolean)
            .join(' ');

          return (
            <div key={dish.dish_id} className={cardClass} style={{ overflow: 'hidden' }}>
              <DishImage
                src={dish.image_url}
                alt={dish.name}
                style={{
                  width: 'calc(100% + 20px)',
                  height: 112,
                  margin: '-10px -10px 6px -10px',
                  borderBottom: '1px solid var(--border)',
                }}
              />
              <div className="dish-card-top">
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 6, minWidth: 0 }}>
                  <span
                    className={`veg-dot ${dish.veg_type}`}
                    style={{ marginTop: 4 }}
                    title={dish.veg_type}
                  />
                  <div style={{ minWidth: 0 }}>
                    <div className="dish-name">{dish.name}</div>
                    {(dish.restaurant_name || dish.restaurant_id) && (
                      <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        {dish.restaurant_name ?? dish.restaurant_id}
                        {dish.cuisine ? ` · ${dish.cuisine}` : ''}
                      </div>
                    )}
                  </div>
                </div>
                <span className="dish-id">{dish.dish_id}</span>
              </div>

              <div className="dish-stats">
                <span>₹{dish.price}</span>
                <span style={{ color: 'var(--text-dim)' }}>·</span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3, color: '#fbbf24' }}>
                  <Star size={12} fill="#fbbf24" /> {dish.rating.toFixed(1)}
                </span>
                {dish.eta_minutes !== null && (
                  <>
                    <span style={{ color: 'var(--text-dim)' }}>·</span>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3, color: 'var(--text-muted)' }}>
                      <Clock size={12} /> {dish.eta_minutes}m
                    </span>
                  </>
                )}
              </div>

              <div className="dish-tags">
                {dish.jain_friendly && <span className="pill pill-emerald" style={{ padding: '1px 6px', fontSize: 10 }}>Jain</span>}
                <span className="pill" style={{ padding: '1px 6px', fontSize: 10 }}>
                  Spice {dish.spice_level}/5
                </span>
                {dish.allergens.length > 0 ? (
                  <span className="pill pill-amber" style={{ padding: '1px 6px', fontSize: 10 }}>
                    {dish.allergens.join(', ')}
                  </span>
                ) : (
                  <span className="pill pill-emerald" style={{ padding: '1px 6px', fontSize: 10 }}>
                    No allergens
                  </span>
                )}
              </div>

              {dish.swap_reason && (
                <div style={{ fontSize: 10.5, color: '#6ee7b7' }}>{dish.swap_reason}</div>
              )}

              {isUnsafe && dish.safety_issues.length > 0 && (
                <div style={{ fontSize: 10.5, color: '#fda4af' }}>
                  {dish.safety_issues[0]}
                </div>
              )}

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: 'auto', paddingTop: 4 }}>
                <span style={{ fontSize: 10.5, color: isUnsafe ? '#fda4af' : '#6ee7b7', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                  {isUnsafe ? (
                    <>Blocked by profile</>
                  ) : (
                    <>
                      <ShieldCheck size={11} /> Safe match
                    </>
                  )}
                </span>
                <button
                  type="button"
                  className={`btn btn-sm ${isUnsafe ? 'btn-danger' : 'btn-primary'}`}
                  disabled={addingId === dish.dish_id}
                  onClick={() => handleAdd(dish)}
                  title={`Add ${dish.dish_id} to cart`}
                >
                  <Plus size={12} />
                  {addingId === dish.dish_id ? 'Adding...' : 'Add'}
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
