import React from 'react';
import { ArrowRight, Clock, Star } from 'lucide-react';
import type { RestaurantDishGroup } from '../utils/guardrails';
import { DishImage } from './DishImage';

interface RestaurantHeaderProps {
  restaurant: RestaurantDishGroup;
  isBestMatch?: boolean;
  onViewMenu: (restaurantId: string) => void;
}

export const RestaurantHeader: React.FC<RestaurantHeaderProps> = ({
  restaurant,
  isBestMatch = false,
  onViewMenu,
}) => {
  const etaText =
    restaurant.min_eta_minutes !== null ? `${restaurant.min_eta_minutes} min` : null;

  return (
    <div className="rest-group-header">
      <div className="rest-header-left">
        <div className="rest-header-thumb">
          <DishImage
            src={restaurant.image_url}
            alt={restaurant.name}
            style={{ width: '100%', height: '100%' }}
          />
        </div>

        <div className="rest-header-info">
          <span className="rest-header-name" title={restaurant.name}>
            {restaurant.name}
          </span>

          {isBestMatch && (
            <span className="rest-header-best">Best Match</span>
          )}

          {!restaurant.is_open && (
            <span className="rest-header-closed">Closed</span>
          )}

          {restaurant.cuisine && (
            <span className="rest-header-cuisine">{restaurant.cuisine}</span>
          )}

          {restaurant.rating > 0 && (
            <>
              <span className="rest-header-divider" aria-hidden="true">|</span>
              <span className="rest-header-rating" title={`Rated ${restaurant.rating.toFixed(1)} out of 5`}>
                <Star size={12} fill="currentColor" />
                {restaurant.rating.toFixed(1)}
              </span>
            </>
          )}

          {etaText && (
            <span className="rest-header-eta" title={`Estimated delivery: ${etaText}`}>
              <Clock size={12} />
              {etaText}
            </span>
          )}
        </div>
      </div>

      <button
        type="button"
        className="rest-header-menu-btn"
        onClick={() => onViewMenu(restaurant.id)}
        aria-label={`View menu for ${restaurant.name}`}
      >
        View Menu <ArrowRight size={12} />
      </button>
    </div>
  );
};
