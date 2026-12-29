import React from 'react';
import { AlertTriangle, Sparkles } from 'lucide-react';
import type { Dish } from '../types';
import { DishCard } from './DishCard';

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
  if (dishes.length === 0) return null;

  const hasDuplicates = dishes.some((d) =>
    duplicateNames.has(`${d.restaurant_id}:${d.name.trim().toLowerCase()}`),
  );
  const hasSwaps = dishes.some((d) => d.is_safe_swap);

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
        {dishes.map((dish) => (
          <DishCard
            key={dish.dish_id}
            dish={dish}
            variant="menu"
            isDuplicate={duplicateNames.has(
              `${dish.restaurant_id}:${dish.name.trim().toLowerCase()}`,
            )}
            onAddDish={onAddDish}
          />
        ))}
      </div>
    </div>
  );
};
