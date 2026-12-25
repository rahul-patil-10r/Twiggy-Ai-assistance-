import React, { useMemo, useState } from 'react';
import { LocateFixed, MapPin, ShieldCheck } from 'lucide-react';
import {
  CITIES,
  findCityForCoords,
  findNearestPreset,
  getCityConfig,
  isPointInsideCity,
} from '../data/cities';

interface LocationPickerProps {
  city: string;
  addressText: string;
  lat: number;
  lng: number;
  onChange: (next: { city: string; address_text: string; lat: number; lng: number }) => void;
  showSecurityNote?: boolean;
}

export const LocationPicker: React.FC<LocationPickerProps> = ({
  city,
  addressText,
  lat,
  lng,
  onChange,
  showSecurityNote = true,
}) => {
  const [locating, setLocating] = useState(false);
  const [geoNotice, setGeoNotice] = useState<{ tone: 'info' | 'warn'; text: string } | null>(null);

  const cityCfg = useMemo(() => getCityConfig(city), [city]);
  const activePreset = useMemo(() => findNearestPreset(cityCfg, lat, lng), [cityCfg, lat, lng]);

  const handleCityChange = (nextCityName: string) => {
    const nextCfg = getCityConfig(nextCityName);
    const defaultArea = nextCfg.areas[0];
    setGeoNotice(null);
    onChange({
      city: nextCfg.name,
      address_text: defaultArea.address,
      lat: defaultArea.lat,
      lng: defaultArea.lng,
    });
  };

  const handlePresetChange = (presetId: string) => {
    if (presetId === 'centroid') {
      setGeoNotice(null);
      onChange({
        city: cityCfg.name,
        address_text: `${cityCfg.name} Center`,
        lat: cityCfg.center.lat,
        lng: cityCfg.center.lng,
      });
      return;
    }
    const preset = cityCfg.areas.find((a) => a.id === presetId);
    if (!preset) return;
    setGeoNotice(null);
    onChange({
      city: cityCfg.name,
      address_text: preset.address,
      lat: preset.lat,
      lng: preset.lng,
    });
  };

  const handleUseMyLocation = () => {
    if (!navigator.geolocation) {
      onChange({
        city: cityCfg.name,
        address_text: `${cityCfg.name} Center`,
        lat: cityCfg.center.lat,
        lng: cityCfg.center.lng,
      });
      setGeoNotice({
        tone: 'warn',
        text: `Browser Geolocation unavailable — fell back cleanly to ${cityCfg.name} centroid.`,
      });
      return;
    }

    setLocating(true);
    setGeoNotice(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const userLat = Number(pos.coords.latitude.toFixed(6));
        const userLng = Number(pos.coords.longitude.toFixed(6));
        const matchedCity = findCityForCoords(userLat, userLng);

        if (matchedCity && isPointInsideCity(matchedCity, userLat, userLng, 0.12)) {
          const nearest = findNearestPreset(matchedCity, userLat, userLng);
          onChange({
            city: matchedCity.name,
            address_text: nearest ? nearest.address : `${matchedCity.name} (GPS Location)`,
            lat: userLat,
            lng: userLng,
          });
          setGeoNotice({
            tone: 'info',
            text: `Location detected inside ${matchedCity.name}! ETAs will update to (${userLat.toFixed(4)}, ${userLng.toFixed(4)}).`,
          });
        } else {
          // Graceful automatic fallback to current city centroid
          onChange({
            city: cityCfg.name,
            address_text: addressText || `${cityCfg.name} Center`,
            lat: cityCfg.center.lat,
            lng: cityCfg.center.lng,
          });
          setGeoNotice({
            tone: 'warn',
            text: `You appear outside the 6 supported cities — fell back gracefully to ${cityCfg.name} centroid so ETAs stay accurate.`,
          });
        }
      },
      () => {
        setLocating(false);
        const fallback = cityCfg.areas[0] ?? {
          address: `${cityCfg.name} Center`,
          lat: cityCfg.center.lat,
          lng: cityCfg.center.lng,
        };
        onChange({
          city: cityCfg.name,
          address_text: fallback.address,
          lat: fallback.lat,
          lng: fallback.lng,
        });
        setGeoNotice({
          tone: 'warn',
          text: `Location permission denied — using ${cityCfg.name} preset area (${fallback.label || 'center'}).`,
        });
      },
      { enableHighAccuracy: false, timeout: 7000, maximumAge: 60000 },
    );
  };

  return (
    <div className="location-box">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5, fontWeight: 700 }}>
          <MapPin size={14} color="var(--accent)" />
          Smart Location Selector (Zero Paid Maps APIs)
        </span>
        <button
          type="button"
          className="btn btn-sm"
          onClick={handleUseMyLocation}
          disabled={locating}
        >
          <LocateFixed size={13} />
          {locating ? 'Locating...' : 'Use my location'}
        </button>
      </div>

      <div className="grid-2">
        <div className="field">
          <label>City (6 supported)</label>
          <select
            className="select"
            value={cityCfg.name}
            onChange={(e) => handleCityChange(e.target.value)}
          >
            {CITIES.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name} {c.hasLateNight ? '🌙' : ''}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label>Preset Area (updates live ETA)</label>
          <select
            className="select"
            value={activePreset?.id ?? 'centroid'}
            onChange={(e) => handlePresetChange(e.target.value)}
          >
            {cityCfg.areas.map((a) => (
              <option key={a.id} value={a.id}>
                {a.label}
              </option>
            ))}
            <option value="centroid">{cityCfg.name} City Centroid</option>
          </select>
        </div>
      </div>

      <div className="field">
        <label>Delivery Address Label</label>
        <input
          className="input"
          type="text"
          value={addressText}
          onChange={(e) => onChange({ city: cityCfg.name, address_text: e.target.value, lat, lng })}
          placeholder="Flat / street / landmark"
        />
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', fontSize: 11.5, color: 'var(--text-muted)' }}>
        <span className="pill mono">
          lat {lat.toFixed(4)}, lng {lng.toFixed(4)}
        </span>
        {cityCfg.hasLateNight && <span className="pill pill-indigo">🌙 Late-Night spots (18:00-02:00 IST)</span>}
        {cityCfg.missingCuisines.length > 0 && (
          <span style={{ fontSize: 11, color: 'var(--text-dim)' }}>
            No {cityCfg.missingCuisines.join(', ')} in {cityCfg.name}
          </span>
        )}
      </div>

      {geoNotice && (
        <div
          className={geoNotice.tone === 'info' ? 'info-banner' : 'error-banner'}
          style={
            geoNotice.tone === 'warn'
              ? {
                  background: 'var(--amber-soft)',
                  borderColor: 'rgba(245, 158, 11, 0.4)',
                  color: '#fde68a',
                }
              : undefined
          }
        >
          {geoNotice.text}
        </div>
      )}

      {showSecurityNote && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 11,
            color: '#6ee7b7',
          }}
        >
          <ShieldCheck size={13} />
          Saved strictly via authenticated <span className="mono">PATCH /api/profile</span> — never controllable by restaurant text or <span className="mono">place_order</span>.
        </div>
      )}
    </div>
  );
};
