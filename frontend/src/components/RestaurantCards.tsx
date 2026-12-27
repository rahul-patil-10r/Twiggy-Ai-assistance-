import React from 'react';
import { ArrowRight, Clock, Heart, Star } from 'lucide-react';
import type { RecommendedRestaurantCard } from '../utils/guardrails';
import { DishImage } from './DishImage';

interface RestaurantCardsProps {
  restaurants: RecommendedRestaurantCard[];
  onViewMenu: (restaurantId: string) => void;
}

export const RestaurantCards: React.FC<RestaurantCardsProps> = ({ restaurants, onViewMenu }) => {
  if (restaurants.length === 0) return null;

  return (
    <div className="rec-rest-wrap">
      <div className="rec-rest-label">Here are great options for you:</div>
      <div className="rec-rest-grid">
        {restaurants.map((rest, idx) => {
          const isBest = idx === 0;
          const etaLabel =
            rest.min_eta_minutes !== null
              ? `${rest.min_eta_minutes}–${rest.min_eta_minutes + 5} min`
              : '25–35 min';
          return (
            <div key={rest.id} className={`rec-rest-card ${isBest ? 'best' : ''}`}>
              <div className="rec-rest-media">
                <DishImage
                  src={rest.image_url}
                  alt={rest.name}
                  style={{ width: '100%', height: '100%' }}
                />
                {isBest && <span className="rec-best-badge">Best Match</span>}
                <span className="rec-rating-pill">
                  <Star size={11} fill="#F59E0B" color="#F59E0B" /> {rest.rating.toFixed(1)}
                </span>
              </div>

              <div className="rec-rest-body">
                <div className="rec-rest-head">
                  <div className="rec-rest-name" title={rest.name}>
                    {rest.name}
                  </div>
                  <button
                    type="button"
                    className="rec-fav-btn"
                    title="Favorite"
                    aria-label={`Favorite ${rest.name}`}
                  >
                    <Heart size={14} />
                  </button>
                </div>

                <div className="rec-rest-cuisine">
                  {rest.cuisine} · <span className="mono">{rest.id}</span>
                </div>

                <div className="rec-rest-meta">
                  <span className={`veg-inline ${rest.has_veg ? 'veg' : 'nonveg'}`}>
                    <span className={`veg-dot ${rest.has_veg ? 'veg' : 'nonveg'}`} />
                    {rest.has_veg ? 'Veg' : 'Non-Veg'}
                  </span>
                  <span className="rec-eta">
                    <Clock size={12} /> {etaLabel}
                  </span>
                  <span className="rec-price-band">{'₹'.repeat(rest.price_band)}</span>
                </div>

                <button
                  type="button"
                  className={`rec-view-btn ${isBest ? 'best' : ''}`}
                  onClick={() => onViewMenu(rest.id)}
                >
                  View Menu <ArrowRight size={13} />
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
