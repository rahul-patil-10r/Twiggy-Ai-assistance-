import React from 'react';
import { AlertTriangle } from 'lucide-react';
import type { Dish } from '../types';
import type { RestaurantDishGroup } from '../utils/guardrails';
import { DishCard } from './DishCard';
import { RestaurantHeader } from './RestaurantHeader';

interface RestaurantGroupProps {
  group: RestaurantDishGroup;
  isBestMatch?: boolean;
  duplicateNames: Set<string>;
  onAddDish: (dish: Dish) => Promise<void>;
  onViewMenu: (restaurantId: string) => void;
}

export const RestaurantGroup: React.FC<RestaurantGroupProps> = ({
  group,
  isBestMatch = false,
  duplicateNames,
  onAddDish,
  onViewMenu,
}) => {
  // Never display an empty restaurant section
  if (!group.dishes || group.dishes.length === 0) return null;

  const hasDuplicates = group.dishes.some((d) =>
    duplicateNames.has(`${group.id}:${d.name.trim().toLowerCase()}`),
  );

  return (
    <section
      className={`rest-group ${isBestMatch ? 'best' : ''} ${group.has_safe_swap ? 'swap' : ''}`}
      data-restaurant-id={group.id}
      aria-label={`${group.name} recommendations`}
    >
      <RestaurantHeader
        restaurant={group}
        isBestMatch={isBestMatch}
        onViewMenu={onViewMenu}
      />

      {hasDuplicates && (
        <div className="rest-group-dup-note">
          <AlertTriangle size={11} /> Similar dish names — check dish ID on cards
        </div>
      )}

      <div className="rest-group-dishes">
        {group.dishes.map((dish) => (
          <DishCard
            key={dish.dish_id}
            dish={dish}
            variant="featured"
            isDuplicate={duplicateNames.has(
              `${group.id}:${dish.name.trim().toLowerCase()}`,
            )}
            onAddDish={onAddDish}
          />
        ))}
      </div>
    </section>
  );
};
