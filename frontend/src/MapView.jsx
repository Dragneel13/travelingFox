import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import { MapContainer, Marker, Polyline, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import { Car, Focus, Layers, MapPin, Navigation, Plus, Flag, Compass } from 'lucide-react'

function hasValidCoords(p) {
  return p && Number.isFinite(Number(p.latitude)) && Number.isFinite(Number(p.longitude))
}

function escapeHtml(text) {
  return String(text || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

// ── OpenStreetMap Tile Providers (CORS & Localhost-safe, authenticated CARTO key) ──
const CARTO_KEY = import.meta.env.VITE_CARTO_API_KEY || 'cb1_4xvn_1_e8243acac2134747f5123527'
const VOYAGER_URL = `https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key=${CARTO_KEY}`

const TILE_PROVIDERS = {
  voyager: {
    id: 'voyager',
    name: 'OpenStreetMap (Voyager)',
    url: VOYAGER_URL,
    subdomains: ['a', 'b', 'c', 'd'],
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions" target="_blank" rel="noreferrer">CARTO</a>',
    maxZoom: 20,
  },
  osmfr: {
    id: 'osmfr',
    name: 'OpenStreetMap (Standard)',
    url: 'https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png',
    subdomains: ['a', 'b', 'c'],
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors',
    maxZoom: 20,
  },
  hot: {
    id: 'hot',
    name: 'OpenStreetMap (Humanitarian)',
    url: 'https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png',
    subdomains: ['a', 'b', 'c'],
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors',
    maxZoom: 19,
  },
}

// ── Google Maps-style Pin Icons ──
function createStartPin(isGps = false) {
  if (isGps) {
    return L.divIcon({
      className: 'gm-pin-wrapper',
      html: `
        <div class="gm-gps-marker" title="Your Current Location">
          <div class="gm-gps-pulse"></div>
          <div class="gm-gps-core"></div>
        </div>
      `,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
      popupAnchor: [0, -14],
    })
  }

  return L.divIcon({
    className: 'gm-pin-wrapper',
    html: `
      <div class="gm-pin gm-pin-start" title="Starting Location (A)">
        <div class="gm-pin-head"><span class="gm-pin-letter">A</span></div>
        <div class="gm-pin-tip"></div>
      </div>
    `,
    iconSize: [28, 36],
    iconAnchor: [14, 34],
    popupAnchor: [0, -32],
  })
}

function createDestPin() {
  return L.divIcon({
    className: 'gm-pin-wrapper',
    html: `
      <div class="gm-pin gm-pin-dest" title="Destination (B)">
        <div class="gm-pin-head"><span class="gm-pin-letter">B</span></div>
        <div class="gm-pin-tip"></div>
      </div>
    `,
    iconSize: [28, 36],
    iconAnchor: [14, 34],
    popupAnchor: [0, -32],
  })
}

function createStopPin(index) {
  return L.divIcon({
    className: 'gm-pin-wrapper',
    html: `
      <div class="gm-pin gm-pin-stop" title="Stop #${index}">
        <div class="gm-pin-head"><span class="gm-pin-letter">${index}</span></div>
        <div class="gm-pin-tip"></div>
      </div>
    `,
    iconSize: [24, 32],
    iconAnchor: [12, 30],
    popupAnchor: [0, -28],
  })
}

function createPoiPin(name) {
  return L.divIcon({
    className: 'gm-pin-wrapper',
    html: `
      <div class="gm-poi-pin" title="${escapeHtml(name)}">
        <div class="gm-poi-dot-inner"></div>
      </div>
    `,
    iconSize: [18, 18],
    iconAnchor: [9, 9],
    popupAnchor: [0, -10],
  })
}

function createTempPin() {
  return L.divIcon({
    className: 'gm-pin-wrapper',
    html: `
      <div class="gm-temp-pin">
        <div class="gm-temp-dot"></div>
      </div>
    `,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
    popupAnchor: [0, -12],
  })
}

// ── Auto-Fit Map to Stops & Route Line ──
function FitBoundsController({ points, geometry, fitTrigger }) {
  const map = useMap()
  useEffect(() => {
    const coords = (geometry?.coordinates?.map(([lon, lat]) => [lat, lon]) || [])
      .concat(points.filter(hasValidCoords).map(p => [Number(p.latitude), Number(p.longitude)]))
    if (coords.length > 0) {
      try {
        if (coords.length === 1) {
          map.setView(coords[0], 14, { animate: true })
        } else {
          map.fitBounds(L.latLngBounds(coords), { padding: [55, 55], maxZoom: 15, animate: true })
        }
      } catch {
        // Fallback gracefully
      }
    }
  }, [map, points, geometry, fitTrigger])
  return null
}

// ── Interactive Map Click Handler to Pick Starting Location or Destination ──
function MapClickHandler({ onMapClick }) {
  useMapEvents({
    click: e => {
      if (onMapClick) {
        onMapClick(e.latlng)
      }
    },
  })
  return null
}

export default function MapView({
  originPlace,
  destinationPlace,
  intermediateStops = [],
  stops = [],
  nearby = [],
  geometry,
  routeSummary,
  onSelectStart,
  onSelectDestination,
  onAddStop,
}) {
  const [fitTrigger, setFitTrigger] = useState(0)
  const [providerKey, setProviderKey] = useState('voyager')
  const [showLayerMenu, setShowLayerMenu] = useState(false)
  const [clickedPoint, setClickedPoint] = useState(null)
  const [clickedLoading, setClickedLoading] = useState(false)

  const activeProvider = TILE_PROVIDERS[providerKey] || TILE_PROVIDERS.voyager

  const route = geometry?.coordinates
    ?.filter(([lon, lat]) => Number.isFinite(lon) && Number.isFinite(lat))
    ?.map(([lon, lat]) => [lat, lon]) || []

  // Accurately resolve start, destination, and intermediate stops
  const startStop = originPlace && hasValidCoords(originPlace)
    ? originPlace
    : (!originPlace && !destinationPlace && stops.length > 1 && hasValidCoords(stops[0]))
      ? stops[0]
      : null

  const destStop = destinationPlace && hasValidCoords(destinationPlace)
    ? destinationPlace
    : (!originPlace && !destinationPlace && stops.length > 1 && hasValidCoords(stops[stops.length - 1]))
      ? stops[stops.length - 1]
      : (!originPlace && !destinationPlace && stops.length === 1 && hasValidCoords(stops[0]))
        ? stops[0]
        : null

  const validIntermediates = (intermediateStops && intermediateStops.length > 0)
    ? intermediateStops.filter(hasValidCoords)
    : (stops.length > 2 ? stops.slice(1, -1).filter(hasValidCoords) : [])

  const validNearby = (nearby || []).filter(hasValidCoords)
  const allStopsForBounds = [startStop, destStop, ...validIntermediates].filter(Boolean)

  // Handle clicking anywhere on the map to set start/destination
  async function handleMapClick(latlng) {
    const lat = latlng.lat
    const lon = latlng.lng
    setClickedLoading(true)
    setClickedPoint({
      latitude: lat,
      longitude: lon,
      name: `Map location (${lat.toFixed(4)}, ${lon.toFixed(4)})`,
    })

    try {
      const apiBase = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
      const res = await fetch(`${apiBase}/api/places/nearest?lat=${lat}&lon=${lon}`)
      if (res.ok) {
        const data = await res.json()
        setClickedPoint({
          id: data.id,
          name: data.name,
          category: data.category,
          address: data.address,
          latitude: data.latitude,
          longitude: data.longitude,
          distanceMeters: data.distance_meters,
        })
      }
    } catch {
      // Keep fallback coords
    } finally {
      setClickedLoading(false)
    }
  }

  const durationMin = routeSummary?.duration_seconds ? Math.round(routeSummary.duration_seconds / 60) : null
  const distanceKm = routeSummary?.distance_meters ? (routeSummary.distance_meters / 1000).toFixed(1) : null

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      {/* ── Google Maps-style Navigation Floating Card ── */}
      {startStop && destStop && route.length > 0 ? (
        <div className="gm-nav-card">
          <div className="gm-nav-title">
            <Car size={18} color="#1e8e3e" />
            <span className="gm-nav-duration">{durationMin ? `${durationMin} min` : 'Route Ready'}</span>
            {distanceKm && <span className="gm-nav-distance">({distanceKm} km)</span>}
          </div>
          <span className="gm-nav-fastest">Fastest road route · OSRM</span>
          <div className="gm-nav-endpoints">
            <span title={startStop.name}>🚩 <b>{startStop.name}</b></span>
            <span>→</span>
            <span title={destStop.name}>🏁 <b>{destStop.name}</b></span>
          </div>
        </div>
      ) : destStop && !startStop ? (
        <div className="gm-nav-card">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '13px', fontWeight: 700, color: '#d93025' }}>
            <Flag size={16} /> Destination: {destStop.name}
          </div>
          <div style={{ fontSize: '11px', color: '#5f6368', marginTop: '4px' }}>
            📍 Select or search a starting location to preview the route.
          </div>
        </div>
      ) : startStop && !destStop ? (
        <div className="gm-nav-card">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '13px', fontWeight: 700, color: '#1e8e3e' }}>
            <Navigation size={16} /> Starting Point: {startStop.name}
          </div>
          <div style={{ fontSize: '11px', color: '#5f6368', marginTop: '4px' }}>
            🏁 Select a destination to preview the complete route.
          </div>
        </div>
      ) : (
        <div className="gm-nav-card" style={{ maxWidth: '240px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', fontWeight: 700, color: '#3c4043' }}>
            <Compass size={15} color="#1a73e8" /> Pune Route Map
          </div>
          <div style={{ fontSize: '10px', color: '#70757a', marginTop: '3px' }}>
            Click anywhere on the map or search to choose starting location & destination.
          </div>
        </div>
      )}

      {/* ── Top-Right Map Controls: Fit Route & Tile Layer Selector ── */}
      <div style={{ position: 'absolute', top: '10px', right: '10px', zIndex: 1000, display: 'flex', gap: '6px' }}>
        <button
          type="button"
          className="gm-map-btn"
          style={{ position: 'static' }}
          onClick={() => setFitTrigger(t => t + 1)}
          title="Fit route in view"
        >
          <Focus size={14} /> Fit Route
        </button>

        <div style={{ position: 'relative' }}>
          <button
            type="button"
            className="gm-map-btn"
            style={{ position: 'static' }}
            onClick={() => setShowLayerMenu(s => !s)}
            title="Switch map layer style"
          >
            <Layers size={14} /> Style
          </button>
          {showLayerMenu && (
            <div
              style={{
                position: 'absolute',
                top: '100%',
                right: 0,
                marginTop: '4px',
                background: '#ffffff',
                border: '1px solid #dadce0',
                borderRadius: '8px',
                padding: '4px',
                boxShadow: '0 4px 14px rgba(0,0,0,0.15)',
                display: 'grid',
                gap: '2px',
                minWidth: '180px',
                zIndex: 1001,
              }}
            >
              {Object.values(TILE_PROVIDERS).map(provider => (
                <button
                  key={provider.id}
                  type="button"
                  style={{
                    border: 0,
                    background: providerKey === provider.id ? '#e8f0fe' : 'transparent',
                    color: providerKey === provider.id ? '#1a73e8' : '#3c4043',
                    padding: '6px 10px',
                    borderRadius: '5px',
                    fontSize: '11px',
                    fontWeight: providerKey === provider.id ? 700 : 500,
                    textAlign: 'left',
                    cursor: 'pointer',
                  }}
                  onClick={() => {
                    setProviderKey(provider.id)
                    setShowLayerMenu(false)
                  }}
                >
                  {provider.name}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* ── Leaflet OpenStreetMap Container ── */}
      <MapContainer
        key={activeProvider.id}
        className="planner-map"
        center={[18.5204, 73.8567]}
        zoom={12}
        scrollWheelZoom
        style={{ width: '100%', height: '100%' }}
      >
        <TileLayer
          url={activeProvider.url}
          subdomains={activeProvider.subdomains}
          attribution={activeProvider.attribution}
          maxZoom={activeProvider.maxZoom}
        />

        <MapClickHandler onMapClick={handleMapClick} />

        {/* ── Google Maps-style Layered Polyline ── */}
        {route.length > 1 && (
          <>
            {/* Outer dark casing for contrast */}
            <Polyline
              positions={route}
              pathOptions={{
                color: '#174ea6',
                weight: 8,
                opacity: 0.85,
                lineCap: 'round',
                lineJoin: 'round',
              }}
            />
            {/* Inner vibrant Google navigation blue line */}
            <Polyline
              positions={route}
              pathOptions={{
                color: '#4285f4',
                weight: 5,
                opacity: 1.0,
                lineCap: 'round',
                lineJoin: 'round',
              }}
            />
          </>
        )}

        {/* ── Starting Point Marker (A / Live GPS) ── */}
        {startStop && (
          <Marker
            position={[Number(startStop.latitude), Number(startStop.longitude)]}
            icon={createStartPin(startStop.id === 'current-location')}
          >
            <Popup>
              <div className="gm-popup-card">
                <div className="gm-popup-header gm-popup-header-start">
                  🚩 STARTING POINT (A)
                </div>
                <b className="gm-popup-title">{startStop.name}</b>
                {startStop.address && <div className="gm-popup-address">{startStop.address}</div>}
                <div className="gm-popup-coord">
                  {Number(startStop.latitude).toFixed(4)}, {Number(startStop.longitude).toFixed(4)}
                </div>
              </div>
            </Popup>
          </Marker>
        )}

        {/* ── Intermediate Stops Markers (1, 2, 3...) ── */}
        {validIntermediates.map((place, idx) => (
          <Marker
            key={`stop-${place.id}-${idx}`}
            position={[Number(place.latitude), Number(place.longitude)]}
            icon={createStopPin(idx + 1)}
          >
            <Popup>
              <div className="gm-popup-card">
                <div className="gm-popup-header gm-popup-header-stop">
                  STOP #{idx + 1}
                </div>
                <b className="gm-popup-title">{place.name}</b>
                {place.address && <div className="gm-popup-address">{place.address}</div>}
              </div>
            </Popup>
          </Marker>
        ))}

        {/* ── Destination Marker (B) ── */}
        {destStop && (
          <Marker
            position={[Number(destStop.latitude), Number(destStop.longitude)]}
            icon={createDestPin()}
          >
            <Popup>
              <div className="gm-popup-card">
                <div className="gm-popup-header gm-popup-header-dest">
                  🏁 DESTINATION (B)
                </div>
                <b className="gm-popup-title">{destStop.name}</b>
                {destStop.address && <div className="gm-popup-address">{destStop.address}</div>}
                <div className="gm-popup-coord">
                  {Number(destStop.latitude).toFixed(4)}, {Number(destStop.longitude).toFixed(4)}
                </div>
              </div>
            </Popup>
          </Marker>
        )}

        {/* ── Nearby Places along Route ── */}
        {validNearby
          .filter(place => place.id !== startStop?.id && place.id !== destStop?.id && !validIntermediates.some(s => s.id === place.id))
          .map(place => (
            <Marker
              key={`nearby-${place.id}`}
              position={[Number(place.latitude), Number(place.longitude)]}
              icon={createPoiPin(place.name)}
            >
              <Popup>
                <div className="gm-popup-card">
                  <div className="gm-popup-header gm-popup-header-poi">
                    NEARBY POI ({place.category?.replace(/_/g, ' ') || 'Place'})
                  </div>
                  <b className="gm-popup-title">{place.name}</b>
                  {place.address && <div className="gm-popup-address">{place.address}</div>}
                  {place.distance_from_route_meters != null && (
                    <div className="gm-popup-distance">
                      {Math.round(place.distance_from_route_meters)}m from road line
                    </div>
                  )}
                  <div className="gm-popup-actions">
                    {onSelectStart && (
                      <button
                        type="button"
                        className="gm-popup-btn"
                        onClick={() => onSelectStart(place)}
                      >
                        🚩 Set as Start
                      </button>
                    )}
                    {onAddStop && (
                      <button
                        type="button"
                        className="gm-popup-btn gm-popup-btn-primary"
                        onClick={() => onAddStop(place)}
                      >
                        <Plus size={12} /> Add Stop
                      </button>
                    )}
                    {onSelectDestination && (
                      <button
                        type="button"
                        className="gm-popup-btn"
                        onClick={() => onSelectDestination(place)}
                      >
                        🏁 Set as Dest
                      </button>
                    )}
                  </div>
                </div>
              </Popup>
            </Marker>
          ))}

        {/* ── Clicked Point Temporary Marker ── */}
        {clickedPoint && (
          <Marker
            position={[clickedPoint.latitude, clickedPoint.longitude]}
            icon={createTempPin()}
          >
            <Popup autoPan>
              <div className="gm-popup-card">
                <div className="gm-popup-header gm-popup-header-temp">
                  📍 SELECTED ON MAP
                </div>
                <b className="gm-popup-title">
                  {clickedLoading ? 'Identifying landmark…' : clickedPoint.name}
                </b>
                {clickedPoint.address && (
                  <div className="gm-popup-address">{clickedPoint.address}</div>
                )}
                <div className="gm-popup-coord">
                  {clickedPoint.latitude.toFixed(4)}, {clickedPoint.longitude.toFixed(4)}
                </div>
                <div className="gm-popup-actions">
                  {onSelectStart && (
                    <button
                      type="button"
                      className="gm-popup-btn gm-popup-btn-start"
                      onClick={() => {
                        onSelectStart(clickedPoint)
                        setClickedPoint(null)
                      }}
                    >
                      🚩 Set as Start (A)
                    </button>
                  )}
                  {onSelectDestination && (
                    <button
                      type="button"
                      className="gm-popup-btn gm-popup-btn-dest"
                      onClick={() => {
                        onSelectDestination(clickedPoint)
                        setClickedPoint(null)
                      }}
                    >
                      🏁 Set as Destination (B)
                    </button>
                  )}
                  {onAddStop && clickedPoint.id && (
                    <button
                      type="button"
                      className="gm-popup-btn gm-popup-btn-primary"
                      onClick={() => {
                        onAddStop(clickedPoint)
                        setClickedPoint(null)
                      }}
                    >
                      <Plus size={12} /> Add Stop
                    </button>
                  )}
                </div>
              </div>
            </Popup>
          </Marker>
        )}

        {/* Fit Bounds Controller */}
        <FitBoundsController
          points={[...allStopsForBounds, ...(validNearby.slice(0, 5))]}
          geometry={geometry}
          fitTrigger={fitTrigger}
        />
      </MapContainer>
    </div>
  )
}
