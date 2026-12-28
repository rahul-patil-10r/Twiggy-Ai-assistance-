import React, { useMemo, useState } from 'react';
import { LocateFixed, MapPin } from 'lucide-react';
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
}) => {
  const [locating, setLocating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const cityCfg = useMemo(() => getCityConfig(city), [city]);
  const activePreset = useMemo(() => findNearestPreset(cityCfg, lat, lng), [cityCfg, lat, lng]);

  const handleCityChange = (nextCityName: string) => {
    const nextCfg = getCityConfig(nextCityName);
    const defaultArea = nextCfg.areas[0];
    setNotice(null);
    onChange({
      city: nextCfg.name,
      address_text: defaultArea.address,
      lat: defaultArea.lat,
      lng: defaultArea.lng,
    });
  };

  const handlePresetChange = (presetId: string) => {
    if (presetId === 'centroid') {
      setNotice(null);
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
    setNotice(null);
    onChange({
      city: cityCfg.name,
      address_text: preset.address,
      lat: preset.lat,
      lng: preset.lng,
    });
  };

  const handleUseMyLocation = () => {
    if (!navigator.geolocation) {
      setNotice(`Location unavailable — using ${cityCfg.name} center.`);
      onChange({
        city: cityCfg.name,
        address_text: addressText || `${cityCfg.name} Center`,
        lat: cityCfg.center.lat,
        lng: cityCfg.center.lng,
      });
      return;
    }

    setLocating(true);
    setNotice(null);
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
            address_text: nearest ? nearest.address : `${matchedCity.name} Current Location`,
            lat: userLat,
            lng: userLng,
          });
          setNotice(`Updated to ${matchedCity.name}.`);
        } else {
          onChange({
            city: cityCfg.name,
            address_text: addressText || `${cityCfg.name} Center`,
            lat: cityCfg.center.lat,
            lng: cityCfg.center.lng,
          });
          setNotice(`Outside service area — keeping ${cityCfg.name}.`);
        }
      },
      () => {
        setLocating(false);
        const fallback = cityCfg.areas[0] ?? {
          label: 'center',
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
        setNotice(`Location permission denied — using ${fallback.label || 'center'}.`);
      },
      { enableHighAccuracy: false, timeout: 7000, maximumAge: 60000 },
    );
  };

  return (
    <div className="location-box">
      <div className="location-header">
        <span className="location-heading">
          <MapPin size={15} color="#D97706" />
          Location
        </span>
        <button
          type="button"
          className="btn btn-sm"
          onClick={handleUseMyLocation}
          disabled={locating}
        >
          <LocateFixed size={13} />
          {locating ? 'Locating...' : 'Use my current location'}
        </button>
      </div>

      <div className="grid-2">
        <div className="field">
          <label>City</label>
          <select
            className="select"
            value={cityCfg.name}
            onChange={(e) => handleCityChange(e.target.value)}
          >
            {CITIES.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label>Area</label>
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
            <option value="centroid">{cityCfg.name} Center</option>
          </select>
        </div>
      </div>

      <div className="field">
        <label>Delivery address</label>
        <input
          className="input"
          type="text"
          value={addressText}
          onChange={(e) => onChange({ city: cityCfg.name, address_text: e.target.value, lat, lng })}
          placeholder="Flat / street / landmark"
        />
      </div>

      {addressText && (
        <div className="selected-address">
          <MapPin size={13} />
          <span>
            {addressText}, {cityCfg.name}
          </span>
        </div>
      )}

      {notice && <div className="location-notice">{notice}</div>}
    </div>
  );
};
