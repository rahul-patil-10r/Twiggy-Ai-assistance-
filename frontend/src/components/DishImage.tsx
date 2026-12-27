import React, { useState } from 'react';

const FALLBACK_URL = '/images/dishes/fallback-dish.svg';

interface DishImageProps {
  src?: string | null;
  alt: string;
  className?: string;
  style?: React.CSSProperties;
}

/** Optimized lazy dish photograph with object-fit: cover and guaranteed fallback. */
export const DishImage: React.FC<DishImageProps> = ({ src, alt, className = '', style }) => {
  const [failed, setFailed] = useState(false);
  const resolved = !src || failed ? FALLBACK_URL : src;

  return (
    <img
      src={resolved}
      alt={alt}
      loading="lazy"
      decoding="async"
      onError={() => {
        if (!failed) setFailed(true);
      }}
      className={className}
      style={{
        objectFit: 'cover',
        display: 'block',
        background: '#1e293b',
        ...style,
      }}
    />
  );
};
