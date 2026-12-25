export interface AreaPreset {
  id: string;
  label: string;
  address: string;
  lat: number;
  lng: number;
}

export interface CityConfig {
  name: string;
  center: { lat: number; lng: number };
  bounds: { minLat: number; maxLat: number; minLng: number; maxLng: number };
  hasLateNight: boolean;
  missingCuisines: string[];
  areas: AreaPreset[];
}

export const ALLERGENS = [
  'peanut',
  'dairy',
  'egg',
  'gluten',
  'soy',
  'tree_nut',
  'shellfish',
] as const;

export const DIET_OPTIONS = [
  { value: 'veg', label: 'Veg', desc: 'Pure vegetarian dishes' },
  { value: 'jain', label: 'Jain', desc: 'Strict veg & jain-friendly' },
  { value: 'eggetarian', label: 'Eggetarian', desc: 'Veg + egg dishes' },
  { value: 'nonveg', label: 'Non-Veg', desc: 'All dish types allowed' },
] as const;

/**
 * Verified lat/lng presets strictly inside each city's seeded restaurant bounds
 * (derived directly from twiggy.db) so ETAs visibly update during live demos
 * with ZERO paid Maps APIs.
 */
export const CITIES: CityConfig[] = [
  {
    name: 'Bengaluru',
    center: { lat: 12.968014, lng: 77.587095 },
    bounds: { minLat: 12.9004, maxLat: 13.0425, minLng: 77.5156, maxLng: 77.6597 },
    hasLateNight: false,
    missingCuisines: ['Biryani', 'Healthy', 'Seafood'],
    areas: [
      { id: 'blr-indiranagar', label: 'Indiranagar (100 Feet Rd)', address: '12th Main, Indiranagar, Bengaluru', lat: 12.9719, lng: 77.6412 },
      { id: 'blr-koramangala', label: 'Koramangala (4th Block)', address: '80 Feet Rd, Koramangala, Bengaluru', lat: 12.9352, lng: 77.6245 },
      { id: 'blr-jayanagar', label: 'Jayanagar (South)', address: '4th Block, Jayanagar, Bengaluru', lat: 12.9250, lng: 77.5838 },
      { id: 'blr-rajajinagar', label: 'Rajajinagar (West)', address: 'Dr Rajkumar Rd, Rajajinagar, Bengaluru', lat: 12.9982, lng: 77.5530 },
      { id: 'blr-hebbal', label: 'Hebbal (North)', address: 'Outer Ring Rd, Hebbal, Bengaluru', lat: 13.0358, lng: 77.5970 },
    ],
  },
  {
    name: 'Mumbai',
    center: { lat: 19.058968, lng: 72.878222 },
    bounds: { minLat: 19.001, maxLat: 19.1404, minLng: 72.8032, maxLng: 72.956 },
    hasLateNight: true,
    missingCuisines: ['Desserts', 'North Indian'],
    areas: [
      { id: 'bom-bandra', label: 'Bandra West', address: 'Linking Road, Bandra West, Mumbai', lat: 19.0607, lng: 72.8362 },
      { id: 'bom-andheri', label: 'Andheri West', address: 'Lokhandwala, Andheri West, Mumbai', lat: 19.1363, lng: 72.8296 },
      { id: 'bom-dadar', label: 'Dadar East', address: 'Shivaji Park, Dadar, Mumbai', lat: 19.0178, lng: 72.8478 },
      { id: 'bom-powai', label: 'Powai', address: 'Hiranandani Gardens, Powai, Mumbai', lat: 19.1197, lng: 72.9051 },
      { id: 'bom-ghatkopar', label: 'Ghatkopar East', address: 'Pant Nagar, Ghatkopar, Mumbai', lat: 19.0860, lng: 72.9081 },
    ],
  },
  {
    name: 'Delhi',
    center: { lat: 28.622484, lng: 77.214566 },
    bounds: { minLat: 28.5476, maxLat: 28.6888, minLng: 77.1333, maxLng: 77.2821 },
    hasLateNight: false,
    missingCuisines: ['Biryani', 'South Indian'],
    areas: [
      { id: 'del-cp', label: 'Connaught Place', address: 'Block B, Connaught Place, New Delhi', lat: 28.6315, lng: 77.2167 },
      { id: 'del-hk', label: 'Hauz Khas', address: 'Hauz Khas Village, New Delhi', lat: 28.5535, lng: 77.1945 },
      { id: 'del-karol', label: 'Karol Bagh', address: 'Ajmal Khan Rd, Karol Bagh, New Delhi', lat: 28.6519, lng: 77.1909 },
      { id: 'del-lajpat', label: 'Lajpat Nagar', address: 'Central Market, Lajpat Nagar, New Delhi', lat: 28.5677, lng: 77.2433 },
      { id: 'del-rajouri', label: 'Rajouri Garden', address: 'Main Market, Rajouri Garden, New Delhi', lat: 28.6415, lng: 77.1520 },
    ],
  },
  {
    name: 'Hyderabad',
    center: { lat: 17.389228, lng: 78.480361 },
    bounds: { minLat: 17.3158, maxLat: 17.4671, minLng: 78.4113, maxLng: 78.5627 },
    hasLateNight: true,
    missingCuisines: ['Chinese', 'Desserts', 'North Indian', 'Street Food'],
    areas: [
      { id: 'hyd-banjara', label: 'Banjara Hills', address: 'Road No. 12, Banjara Hills, Hyderabad', lat: 17.4126, lng: 78.4480 },
      { id: 'hyd-jubilee', label: 'Jubilee Hills', address: 'Road No. 36, Jubilee Hills, Hyderabad', lat: 17.4326, lng: 78.4180 },
      { id: 'hyd-secbad', label: 'Secunderabad', address: 'SD Road, Secunderabad, Hyderabad', lat: 17.4399, lng: 78.4983 },
      { id: 'hyd-begumpet', label: 'Begumpet', address: 'Prakash Nagar, Begumpet, Hyderabad', lat: 17.4440, lng: 78.4620 },
      { id: 'hyd-charminar', label: 'Old City / Charminar', address: 'Laad Bazaar, Old City, Hyderabad', lat: 17.3616, lng: 78.4747 },
    ],
  },
  {
    name: 'Chennai',
    center: { lat: 13.06893, lng: 80.274672 },
    bounds: { minLat: 13.0059, maxLat: 13.1567, minLng: 80.2166, maxLng: 80.3477 },
    hasLateNight: true,
    missingCuisines: ['Desserts', 'Street Food'],
    areas: [
      { id: 'chn-tnagar', label: 'T. Nagar', address: 'Pondy Bazaar, T. Nagar, Chennai', lat: 13.0418, lng: 80.2341 },
      { id: 'chn-adyar', label: 'Adyar', address: 'LB Road, Adyar, Chennai', lat: 13.0095, lng: 80.2565 },
      { id: 'chn-annanagar', label: 'Anna Nagar', address: '2nd Avenue, Anna Nagar, Chennai', lat: 13.0850, lng: 80.2206 },
      { id: 'chn-mylapore', label: 'Mylapore', address: 'Luz Church Rd, Mylapore, Chennai', lat: 13.0339, lng: 80.2698 },
      { id: 'chn-nungam', label: 'Nungambakkam', address: 'Khader Nawaz Khan Rd, Chennai', lat: 13.0569, lng: 80.2425 },
    ],
  },
  {
    name: 'Pune',
    center: { lat: 18.51159, lng: 73.874473 },
    bounds: { minLat: 18.4526, maxLat: 18.5898, minLng: 73.7925, maxLng: 73.9398 },
    hasLateNight: false,
    missingCuisines: ['Biryani', 'Healthy', 'Seafood'],
    areas: [
      { id: 'pnq-koregaon', label: 'Koregaon Park', address: 'North Main Rd, Koregaon Park, Pune', lat: 18.5362, lng: 73.8940 },
      { id: 'pnq-kothrud', label: 'Kothrud', address: 'Paud Road, Kothrud, Pune', lat: 18.5074, lng: 73.8077 },
      { id: 'pnq-viman', label: 'Viman Nagar', address: 'Phoenix Rd, Viman Nagar, Pune', lat: 18.5679, lng: 73.9143 },
      { id: 'pnq-baner', label: 'Baner', address: 'Baner Road, Pune', lat: 18.5590, lng: 73.8020 },
      { id: 'pnq-camp', label: 'Camp / MG Road', address: 'East Street, Camp, Pune', lat: 18.5136, lng: 73.8800 },
    ],
  },
];

export function getCityConfig(cityName: string): CityConfig {
  return (
    CITIES.find((c) => c.name.toLowerCase() === cityName.trim().toLowerCase()) ??
    CITIES[0]
  );
}

export function isPointInsideCity(city: CityConfig, lat: number, lng: number, pad = 0.08): boolean {
  return (
    lat >= city.bounds.minLat - pad &&
    lat <= city.bounds.maxLat + pad &&
    lng >= city.bounds.minLng - pad &&
    lng <= city.bounds.maxLng + pad
  );
}

export function findCityForCoords(lat: number, lng: number): CityConfig | null {
  for (const city of CITIES) {
    if (isPointInsideCity(city, lat, lng, 0.12)) {
      return city;
    }
  }
  return null;
}

export function haversineKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const toRad = (v: number) => (v * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
}

export function findNearestPreset(city: CityConfig, lat: number, lng: number): AreaPreset | null {
  let best: AreaPreset | null = null;
  let bestDist = Infinity;
  for (const area of city.areas) {
    const d = haversineKm(lat, lng, area.lat, area.lng);
    if (d < bestDist) {
      bestDist = d;
      best = area;
    }
  }
  return bestDist < 1.2 ? best : null;
}
