import React, { useState } from 'react';
import { AlertTriangle, Check, Clock, Plus, ShieldCheck, Sparkles, Star } from 'lucide-react';
import type { Dish } from '../types';
import { DishImage } from './DishImage';

interface DishCardProps {
  dish: Dish;
  isDuplicate?: boolean;
  variant?: 'featured' | 'menu';
  onAddDish: (dish: Dish) => Promise<void>;
}

export const DishCard: React.FC<DishCardProps> = ({
  dish,
  isDuplicate = false,
  variant = 'featured',
  onAddDish,
}) => {
  const [adding, setAdding] = useState(false);
  const [justAdded, setJustAdded] = useState(false);

  const isUnsafe = dish.is_safe_for_user === false;

  const handleAdd = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (adding) return;
    setAdding(true);
    try {
      await onAddDish(dish);
      setJustAdded(true);
      window.setTimeout(() => setJustAdded(false), 1200);
    } finally {
      setAdding(false);
    }
  };

  if (variant === 'menu') {
    const cardClass = [
      'dish-card',
      dish.is_safe_swap ? 'swap' : '',
      isDuplicate ? 'duplicate' : '',
      isUnsafe ? 'unsafe' : '',
    ]
      .filter(Boolean)
      .join(' ');

    return (
      <div className={cardClass} style={{ overflow: 'hidden' }}>
        <DishImage
          src={dish.image_url}
          alt={dish.name}
          style={{
            width: 'calc(100% + 20px)',
            height: 118,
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
          {dish.jain_friendly && (
            <span className="pill pill-emerald" style={{ padding: '1px 6px', fontSize: 10 }}>
              Jain
            </span>
          )}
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

        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            marginTop: 'auto',
            paddingTop: 4,
          }}
        >
          <span
            style={{
              fontSize: 10.5,
              color: isUnsafe ? '#fda4af' : '#6ee7b7',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 3,
            }}
          >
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
            disabled={adding}
            onClick={handleAdd}
            title={`Add ${dish.dish_id} to cart`}
          >
            {justAdded ? <Check size={12} /> : <Plus size={12} />}
            {adding ? 'Adding...' : justAdded ? 'Added' : 'Add'}
          </button>
        </div>
      </div>
    );
  }

  // Featured food-first card used inside RestaurantGroup in chat
  const featuredClass = [
    'food-dish-card',
    dish.is_safe_swap ? 'swap' : '',
    isDuplicate ? 'duplicate' : '',
    isUnsafe ? 'unsafe' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <article className={featuredClass} title={`${dish.name} · ₹${dish.price} · ${dish.dish_id}`}>
      <div className="food-dish-media">
        <DishImage
          src={dish.image_url}
          alt={dish.name}
          className="food-dish-img"
        />

        {/* Minimal relevant indicators (top-left) */}
        <div className="food-dish-top-left">
          <span
            className={`food-dish-veg-chip ${dish.veg_type}`}
            title={
              dish.veg_type === 'veg'
                ? 'Vegetarian'
                : dish.veg_type === 'egg'
                  ? 'Contains Egg'
                  : 'Non-vegetarian'
            }
          >
            <span className={`veg-dot ${dish.veg_type}`} />
          </span>

          {dish.is_safe_swap && (
            <span className="food-dish-badge swap">
              <Sparkles size={10} /> Swap
            </span>
          )}

          {dish.jain_friendly && (
            <span className="food-dish-badge jain">Jain</span>
          )}

          {isDuplicate && (
            <span className="food-dish-badge dup" title="Multiple dishes share this name — compare dish ID">
              {dish.dish_id}
            </span>
          )}

          {isUnsafe && (
            <span className="food-dish-badge unsafe" title={dish.safety_issues[0] ?? 'Blocked by profile'}>
              <AlertTriangle size={10} /> Alert
            </span>
          )}

          {!isUnsafe && dish.allergens.length > 0 && (
            <span
              className="food-dish-badge allergen"
              title={`Contains: ${dish.allergens.join(', ')}`}
            >
              {dish.allergens.length === 1 ? dish.allergens[0] : `${dish.allergens.length} allergens`}
            </span>
          )}
        </div>

        {/* Accessible Add to Cart button (top-right) */}
        <button
          type="button"
          className={`food-dish-add-btn ${isUnsafe ? 'unsafe' : ''} ${justAdded ? 'added' : ''}`}
          disabled={adding}
          onClick={handleAdd}
          aria-label={`Add ${dish.name} to cart`}
          title={`Add ${dish.name} (${dish.dish_id}) · ₹${dish.price}`}
        >
          {justAdded ? (
            <>
              <Check size={12} /> Added
            </>
          ) : (
            <>
              <Plus size={12} /> {adding ? '…' : 'Add'}
            </>
          )}
        </button>

        {/* Food-first bottom gradient overlay: Dish Name + Yellow Price */}
        <div className="food-dish-overlay">
          <div className="food-dish-name" title={dish.name}>
            {dish.name}
          </div>
          <div className="food-dish-price">₹{dish.price}</div>
        </div>
      </div>

      {isUnsafe && dish.safety_issues.length > 0 && (
        <div className="food-dish-safety-note">
          <AlertTriangle size={11} /> {dish.safety_issues[0]}
        </div>
      )}
    </article>
  );
};
