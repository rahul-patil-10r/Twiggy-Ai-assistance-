import React from 'react';

interface GenieMascotProps {
  size?: number;
  waving?: boolean;
}

/** Friendly Twiggy Genie chef-bot brand emblem (clean vector mark, not a food photo). */
export const GenieMascot: React.FC<GenieMascotProps> = ({ size = 40, waving = false }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 64 64"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    aria-hidden="true"
    style={{ flexShrink: 0 }}
  >
    <rect x="6" y="18" width="52" height="40" rx="18" fill="#FFD84D" />
    {/* Chef hat */}
    <path
      d="M21 22C17 22 14 19 14 15.5C14 12.2 16.6 9.5 19.8 9.2C21.5 6.1 24.8 4 28.6 4C30.4 4 32 4.5 32 4.5C32 4.5 33.6 4 35.4 4C39.2 4 42.5 6.1 44.2 9.2C47.4 9.5 50 12.2 50 15.5C50 19 47 22 43 22H21Z"
      fill="#FFFFFF"
      stroke="#202938"
      strokeWidth="2.4"
      strokeLinejoin="round"
    />
    {/* Screen face */}
    <rect x="16" y="27" width="32" height="22" rx="9" fill="#202938" />
    {/* Eyes */}
    <circle cx="26" cy="36.5" r="3" fill="#FFFFFF" />
    <circle cx="38" cy="36.5" r="3" fill="#FFFFFF" />
    {/* Smile */}
    <path
      d="M28 43C29.3 44.5 34.7 44.5 36 43"
      stroke="#FFD84D"
      strokeWidth="2.4"
      strokeLinecap="round"
    />
    {waving && (
      <path
        d="M54 36L60 28"
        stroke="#202938"
        strokeWidth="3.5"
        strokeLinecap="round"
      />
    )}
  </svg>
);
