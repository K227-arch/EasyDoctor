import { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import markerIcon from 'leaflet/dist/images/marker-icon.png';
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png';
import markerShadow from 'leaflet/dist/images/marker-shadow.png';
// The same styles as the Django pages' picker (one shared file, not a copy).
import '../../../FRONTEND/static/css/location-picker.css';

/*
 * Map location picker, as partials/_location_picker.html and
 * static/js/location-picker.js: a place search, "Use my location" and a map
 * with a draggable pin. What the user picks is passed to onPick({ address,
 * district }), which fills the form's own fields; they stay editable and
 * nothing extra is saved.
 *
 * Free and keyless: OpenStreetMap map (Leaflet) and place search (Nominatim).
 * Nominatim allows at most one request a second and no search-as-you-type,
 * so searching happens on Search (or Enter) and lookups are spaced out.
 */

// Bundlers rename Leaflet's marker images, so point the default icon at them.
const PIN = L.icon({
  iconUrl: markerIcon,
  iconRetinaUrl: markerIcon2x,
  shadowUrl: markerShadow,
  iconSize: [25, 41],
  iconAnchor: [12, 41],
  popupAnchor: [1, -34],
  shadowSize: [41, 41],
});

const KAMPALA = [0.3476, 32.5825];
const NOMINATIM = 'https://nominatim.openstreetmap.org';
const MIN_GAP_MS = 1100; // Nominatim: at most one request per second

let lastRequest = 0;
let queue = Promise.resolve();

/* One Nominatim request at a time, at most one per second. */
function nominatim(path, params) {
  const run = queue.then(async () => {
    const gap = lastRequest + MIN_GAP_MS - Date.now();
    if (gap > 0) await new Promise((resolve) => { setTimeout(resolve, gap); });
    lastRequest = Date.now();
    const query = new URLSearchParams({ format: 'jsonv2', 'accept-language': 'en', ...params });
    // Nominatim requires a Referer: send only the site's origin.
    const response = await fetch(`${NOMINATIM}${path}?${query}`, { referrerPolicy: 'strict-origin-when-cross-origin' });
    if (!response.ok) throw new Error(`Nominatim ${response.status}`);
    return response.json();
  });
  queue = run.catch(() => {});
  return run;
}

/*
 * OpenStreetMap reports Ugandan districts in different fields: Wakiso as the
 * "state", Kampala as the city, Mbarara as "Mbarara City", and some places
 * only by region ("Central Region"), which is not a district.
 */
function districtFrom(address) {
  if (!address) return '';
  for (const candidate of [address.state, address.state_district, address.county, address.city, address.town]) {
    const name = (candidate || '').replace(/\s+(District|City)$/i, '').trim();
    if (name && !/Region$/i.test(name)) return name;
  }
  return '';
}

/* A readable address without the country and region at the end. */
function shortAddress(place) {
  return (place.display_name || '')
    .split(',')
    .map((part) => part.trim())
    .filter((part) => part && part !== 'Uganda' && !/Region$/.test(part))
    .join(', ');
}

const START_MESSAGE = (hasDistrict) => (
  `Search for a place, use your current location, or drag the pin. The address${hasDistrict ? ' and district' : ''} below fill in automatically, and you can still edit them.`
);

export default function LocationPicker({ onPick, hasDistrict = true }) {
  const mapElement = useRef(null);
  const map = useRef(null);
  const marker = useRef(null);
  const lookUpId = useRef(0);
  const pick = useRef(onPick);
  pick.current = onPick;

  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [status, setStatus] = useState(START_MESSAGE(hasDistrict));
  const [searching, setSearching] = useState(false);
  const [locating, setLocating] = useState(false);
  const [unavailable, setUnavailable] = useState(false);

  const fill = (place) => {
    const values = {};
    const address = shortAddress(place);
    const district = districtFrom(place.address);
    if (address) values.address = address;
    if (district) values.district = district;
    if (Object.keys(values).length) pick.current(values);
  };

  const lookUp = async (latlng) => {
    const id = ++lookUpId.current;
    setStatus('Looking up the address…');
    try {
      const place = await nominatim('/reverse', { lat: latlng.lat, lon: latlng.lng, zoom: 18, addressdetails: 1 });
      if (id !== lookUpId.current) return; // the pin has moved again since
      if (!place || place.error) {
        setStatus('No address was found at this spot. Please type it in below.');
        return;
      }
      fill(place);
      setStatus('Address filled in. Check it below and add a landmark if it helps.');
    } catch {
      if (id === lookUpId.current) setStatus('The address could not be looked up. Please type it in below.');
    }
  };
  const lookUpRef = useRef(lookUp);
  lookUpRef.current = lookUp;

  const moveTo = (latlng, zoom) => {
    marker.current.setLatLng(latlng);
    map.current.setView(latlng, zoom || map.current.getZoom());
  };

  useEffect(() => {
    let created;
    try {
      created = L.map(mapElement.current).setView(KAMPALA, 12);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        // OpenStreetMap blocks tile requests without a Referer, and the site's
        // policy (same-origin) sends none cross-site: send just the origin.
        referrerPolicy: 'strict-origin-when-cross-origin',
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(created);
      const pin = L.marker(KAMPALA, { draggable: true, title: 'Drag to the exact location', icon: PIN }).addTo(created);
      pin.on('dragend', () => lookUpRef.current(pin.getLatLng()));
      created.on('click', (event) => {
        pin.setLatLng(event.latlng);
        lookUpRef.current(event.latlng);
      });
      map.current = created;
      marker.current = pin;
    } catch (error) {
      console.error('Location picker:', error);
      setUnavailable(true);
      setStatus('The map could not load. You can still type the address below.');
    }
    return () => {
      if (created) created.remove();
      map.current = null;
      marker.current = null;
    };
  }, []);

  const choose = (place) => {
    const latlng = L.latLng(parseFloat(place.lat), parseFloat(place.lon));
    setResults([]);
    setQuery(shortAddress(place));
    moveTo(latlng, 17);
    fill(place);
    setStatus('Address filled in. Drag the pin if it is not quite right.');
  };

  const search = async () => {
    const text = query.trim();
    if (text.length < 3) {
      setStatus('Type at least 3 letters of a place, area or landmark, then press Search.');
      return;
    }
    setResults([]);
    setStatus('Searching…');
    setSearching(true);
    try {
      const places = await nominatim('/search', { q: text, countrycodes: 'ug', addressdetails: 1, limit: 5 });
      if (!places.length) {
        setStatus('No places found. Try a nearby town or landmark, or drag the pin.');
      } else if (places.length === 1) {
        choose(places[0]);
      } else {
        setResults(places);
        setStatus('Choose the right place from the list.');
      }
    } catch {
      setStatus('Search is not available right now. Drag the pin or type the address below.');
    } finally {
      setSearching(false);
    }
  };

  const locate = () => {
    if (!navigator.geolocation) {
      setStatus('Your browser cannot share your location. Search or drag the pin instead.');
      return;
    }
    setStatus('Finding your location…');
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (result) => {
        setLocating(false);
        const latlng = L.latLng(result.coords.latitude, result.coords.longitude);
        moveTo(latlng, 17);
        lookUp(latlng);
      },
      (error) => {
        setLocating(false);
        setStatus(error.code === error.PERMISSION_DENIED
          ? 'Location access was blocked. Allow it in your browser, or search instead.'
          : 'Your location could not be found. Search or drag the pin instead.');
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 },
    );
  };

  return (
    <div className={`location-picker${unavailable ? ' is-unavailable' : ''}`}>
      <p className="location-picker-label">Find the location on the map</p>
      <div className="location-picker-controls">
        {/* No name attribute: the search text is never submitted with the form. */}
        <input type="search" className="location-picker-query" value={query}
               placeholder="Area, town or landmark, e.g. Ntinda" aria-label="Search for a place in Uganda"
               autoComplete="off" onChange={(event) => setQuery(event.target.value)}
               onKeyDown={(event) => {
                 if (event.key === 'Enter') {
                   event.preventDefault(); // search instead of submitting the form
                   search();
                 }
               }} />
        <button type="button" className="location-picker-button" onClick={search} disabled={searching}>Search</button>
        <button type="button" className="location-picker-button location-picker-locate" onClick={locate} disabled={locating}>
          <span aria-hidden="true">&#8982;</span> Use my location
        </button>
      </div>
      <ul className="location-picker-results" hidden={!results.length}>
        {results.map((place) => (
          <li key={place.place_id}><button type="button" onClick={() => choose(place)}>{shortAddress(place)}</button></li>
        ))}
      </ul>
      <div className="location-picker-map" ref={mapElement}></div>
      <p className="location-picker-status" role="status">{status}</p>
    </div>
  );
}
