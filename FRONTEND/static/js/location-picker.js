/*
 * EasyDoctor location picker (see templates/partials/_location_picker.html).
 *
 * Free and keyless:
 *   - Leaflet with OpenStreetMap tiles for the map and draggable pin
 *   - Nominatim (OpenStreetMap's geocoder) to search for places in Uganda and
 *     to turn a pin position into an address
 *   - the browser's own geolocation for "Use my location" (needs HTTPS or
 *     localhost)
 *
 * Nominatim's usage policy allows at most one request per second and no
 * search-as-you-type, so searching happens when the user presses Search (or
 * Enter) and pin lookups are spaced out. For heavier use, switch to a hosted
 * geocoder.
 *
 * The picker only fills in the form's existing inputs. If the map cannot
 * load, the inputs still work as plain text fields.
 */
(function () {
    'use strict';

    var KAMPALA = [0.3476, 32.5825];
    var NOMINATIM = 'https://nominatim.openstreetmap.org';
    var MIN_GAP_MS = 1100; // Nominatim: at most one request per second

    var lastRequest = 0;

    function wait(ms) {
        return new Promise(function (resolve) { setTimeout(resolve, ms); });
    }

    // One Nominatim request at a time, at most one per second.
    var queue = Promise.resolve();
    function nominatim(path, params) {
        var run = queue.then(async function () {
            var gap = lastRequest + MIN_GAP_MS - Date.now();
            if (gap > 0) await wait(gap);
            lastRequest = Date.now();
            var query = new URLSearchParams(Object.assign({ format: 'jsonv2', 'accept-language': 'en' }, params));
            // Nominatim also requires a Referer: send only the site's origin.
            var response = await fetch(NOMINATIM + path + '?' + query.toString(), {
                referrerPolicy: 'strict-origin-when-cross-origin',
            });
            if (!response.ok) throw new Error('Nominatim ' + response.status);
            return response.json();
        });
        queue = run.catch(function () {});
        return run;
    }

    function byId(id) {
        return id ? document.getElementById(id) : null;
    }

    // OpenStreetMap reports Ugandan districts in different fields: Wakiso as
    // the "state", Kampala as the city, Mbarara as "Mbarara City", and some
    // places only by region ("Central Region"), which is not a district.
    function districtFrom(address) {
        if (!address) return '';
        var candidates = [address.state, address.state_district, address.county, address.city, address.town];
        for (var i = 0; i < candidates.length; i++) {
            var name = (candidates[i] || '').replace(/\s+(District|City)$/i, '').trim();
            if (name && !/Region$/i.test(name)) return name;
        }
        return '';
    }

    // A readable address without the country and region at the end.
    function shortAddress(place) {
        return (place.display_name || '')
            .split(',')
            .map(function (part) { return part.trim(); })
            .filter(function (part) { return part && part !== 'Uganda' && !/Region$/.test(part); })
            .join(', ');
    }

    function setValue(input, value) {
        if (!input || !value) return;
        var max = input.maxLength > 0 ? input.maxLength : value.length;
        input.value = value.slice(0, max);
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function setUp(root) {
        var fields = {
            address: byId(root.dataset.address),
            district: byId(root.dataset.district),
            lat: byId(root.dataset.lat),
            lng: byId(root.dataset.lng),
        };
        var status = root.querySelector('[data-location-status]');
        var searchInput = root.querySelector('[data-location-query]');
        var searchButton = root.querySelector('[data-location-search]');
        var results = root.querySelector('[data-location-results]');
        var locate = root.querySelector('[data-location-locate]');
        function say(message) { status.textContent = message; }

        // Start from saved coordinates (hospitals) or Kampala.
        var start = KAMPALA;
        var zoom = 12;
        if (fields.lat && fields.lng && fields.lat.value && fields.lng.value) {
            start = [parseFloat(fields.lat.value), parseFloat(fields.lng.value)];
            zoom = 16;
        }

        var map = L.map(root.querySelector('[data-location-map]')).setView(start, zoom);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            // OpenStreetMap blocks tile requests without a Referer, and the
            // site's policy (SECURE_REFERRER_POLICY = 'same-origin') sends
            // none cross-site. Send just the site's origin, never the path.
            referrerPolicy: 'strict-origin-when-cross-origin',
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        }).addTo(map);
        var marker = L.marker(start, { draggable: true, title: 'Drag to the exact location' }).addTo(map);

        function fill(place, latlng) {
            setValue(fields.address, shortAddress(place));
            setValue(fields.district, districtFrom(place.address));
            if (latlng) {
                setValue(fields.lat, latlng.lat.toFixed(6));
                setValue(fields.lng, latlng.lng.toFixed(6));
            }
        }

        function moveTo(latlng, newZoom) {
            marker.setLatLng(latlng);
            map.setView(latlng, newZoom || map.getZoom());
        }

        var lookUpId = 0;
        async function lookUp(latlng) {
            var id = ++lookUpId;
            say('Looking up the address…');
            try {
                var place = await nominatim('/reverse', {
                    lat: latlng.lat, lon: latlng.lng, zoom: 18, addressdetails: 1,
                });
                if (id !== lookUpId) return; // the pin has moved again since
                if (!place || place.error) {
                    fill({}, latlng);
                    say('No address was found at this spot. Please type it in below.');
                    return;
                }
                fill(place, latlng);
                say('Address filled in. Check it below and add a landmark if it helps.');
            } catch (error) {
                if (id !== lookUpId) return;
                fill({}, latlng);
                say('The address could not be looked up. Please type it in below.');
            }
        }

        // Drag the pin, or click the map, to choose a spot.
        marker.on('dragend', function () { lookUp(marker.getLatLng()); });
        map.on('click', function (event) {
            moveTo(event.latlng);
            lookUp(event.latlng);
        });

        // Search: on button press or Enter, never while typing.
        function clearResults() {
            results.innerHTML = '';
            results.hidden = true;
        }

        function choose(place) {
            var latlng = L.latLng(parseFloat(place.lat), parseFloat(place.lon));
            clearResults();
            searchInput.value = shortAddress(place);
            moveTo(latlng, 17);
            fill(place, latlng);
            say('Address filled in. Drag the pin if it is not quite right.');
        }

        async function search() {
            var text = searchInput.value.trim();
            if (text.length < 3) {
                say('Type at least 3 letters of a place, area or landmark, then press Search.');
                return;
            }
            clearResults();
            say('Searching…');
            searchButton.disabled = true;
            try {
                var places = await nominatim('/search', {
                    q: text, countrycodes: 'ug', addressdetails: 1, limit: 5,
                });
                if (!places.length) {
                    say('No places found. Try a nearby town or landmark, or drag the pin.');
                    return;
                }
                if (places.length === 1) {
                    choose(places[0]);
                    return;
                }
                places.forEach(function (place) {
                    var item = document.createElement('li');
                    var button = document.createElement('button');
                    button.type = 'button';
                    button.textContent = shortAddress(place);
                    button.addEventListener('click', function () { choose(place); });
                    item.appendChild(button);
                    results.appendChild(item);
                });
                results.hidden = false;
                say('Choose the right place from the list.');
            } catch (error) {
                say('Search is not available right now. Drag the pin or type the address below.');
            } finally {
                searchButton.disabled = false;
            }
        }

        searchButton.addEventListener('click', search);
        searchInput.addEventListener('keydown', function (event) {
            if (event.key === 'Enter') {
                event.preventDefault(); // search instead of submitting the form
                search();
            }
        });

        // "Use my location": the browser's geolocation.
        locate.addEventListener('click', function () {
            if (!navigator.geolocation) {
                say('Your browser cannot share your location. Search or drag the pin instead.');
                return;
            }
            say('Finding your location…');
            locate.disabled = true;
            navigator.geolocation.getCurrentPosition(
                function (result) {
                    locate.disabled = false;
                    var latlng = L.latLng(result.coords.latitude, result.coords.longitude);
                    moveTo(latlng, 17);
                    lookUp(latlng);
                },
                function (error) {
                    locate.disabled = false;
                    say(error.code === error.PERMISSION_DENIED
                        ? 'Location access was blocked. Allow it in your browser, or search instead.'
                        : 'Your location could not be found. Search or drag the pin instead.');
                },
                { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 }
            );
        });
    }

    document.addEventListener('DOMContentLoaded', function () {
        document.querySelectorAll('[data-location-picker]').forEach(function (root) {
            try {
                if (typeof L === 'undefined') throw new Error('Leaflet did not load');
                setUp(root);
            } catch (error) {
                console.error('Location picker:', error);
                root.classList.add('is-unavailable');
                root.querySelector('[data-location-status]').textContent =
                    'The map could not load. You can still type the address below.';
            }
        });
    });
})();
