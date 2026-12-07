import { useState } from 'react'
import { Bookmark, ExternalLink, MapPin, Route, Footprints, Clock3, Phone, Globe2, Navigation } from 'lucide-react'
import { mapsSearchUrl } from './api.js'

const tones = { park: 'green', garden: 'green', museum: 'amber', historic_site: 'terracotta', restaurant: 'rose', cafe: 'rose', place_of_worship: 'violet', artwork: 'blue', attraction: 'blue' }

function websiteHref(value) {
  if (!value) return null
  try {
    const url = new URL(/^https?:\/\//i.test(value) ? value : `https://${value}`)
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null
  } catch { return null }
}

export function PlacePhoto({ place }) {
  const [broken, setBroken] = useState(false)
  return <div className={`place-photo ${tones[place.category] || 'neutral'}`}>
    {place.image?.url && !broken
      ? <img src={place.image.url} alt={place.name} loading="lazy" onError={() => setBroken(true)} />
      : <div className="photo-placeholder"><span className="placeholder-symbol">{(place.category || 'place').slice(0, 1).toUpperCase()}</span><span>No verified photo</span></div>}
    {place.image?.attribution && !broken && <small className="photo-credit">{place.image.attribution} · {place.image.license_url ? <a href={place.image.license_url} target="_blank" rel="noreferrer">{place.image.license}</a> : place.image.license}</small>}
  </div>
}

export default function PlaceCard({ place, saved, onSave, onPlan, onPlanTo, onVisit, compact = false }) {
  return <article className={`place-card ${compact ? 'compact' : ''}`}>
    <PlacePhoto place={place} />
    <div className="place-card-body">
      <div className="place-meta"><span className="category-tag">{(place.category || 'place').replace(/_/g, ' ')}</span>{place.distance_from_route_meters != null && <span className="distance-tag"><MapPin size={12}/>{place.distance_from_route_meters < 1000 ? `${Math.round(place.distance_from_route_meters)} m from route` : `${(place.distance_from_route_meters / 1000).toFixed(1)} km from route`}</span>}</div>
      <h3>{place.name}</h3>
      {place.name_local && <div className="local-name">{place.name_local}</div>}
      {place.description && <p className="place-description">{place.description}</p>}
      {place.address && <div className="place-fact"><MapPin size={12}/><span>{place.address}</span></div>}
      {!place.address && !place.description && <p className="place-description">Address details aren’t available in the source record.</p>}
      {(place.opening_hours || place.phone || websiteHref(place.website)) && <div className="place-facts">
        {place.opening_hours && <div className="place-fact"><Clock3 size={12}/><span>{place.opening_hours}</span></div>}
        {place.phone && <a className="place-fact" href={`tel:${String(place.phone).replace(/[^+\d]/g, '')}`}><Phone size={12}/><span>{place.phone}</span></a>}
        {websiteHref(place.website) && <a className="place-fact" href={websiteHref(place.website)} target="_blank" rel="noreferrer"><Globe2 size={12}/><span>Website</span></a>}
      </div>}
      {!!place.tags?.length && <div className="place-tags">{place.tags.slice(0, 3).map(tag => <span key={tag}>{tag.replace(/_/g, ' ')}</span>)}</div>}
      <div className="place-coordinate"><MapPin size={13}/>{Number(place.latitude).toFixed(4)}, {Number(place.longitude).toFixed(4)}</div>
      <div className="place-actions">
        {onSave && <button className={`small-action ${saved ? 'is-saved' : ''}`} onClick={onSave} aria-label={saved ? `Remove ${place.name} from saved places` : `Save ${place.name}`}><Bookmark size={15} fill={saved ? 'currentColor' : 'none'}/>{saved ? 'Saved' : 'Save'}</button>}
        {onPlanTo && <button className="small-action plan-to-action" onClick={onPlanTo} title={`Start a trip to ${place.name}`}><Navigation size={14}/>Plan trip here</button>}
        {onPlan && <button className="small-action" onClick={onPlan}><Route size={15}/>Add to route</button>}
        {onVisit && <button className="small-action quiet-action" onClick={onVisit}><Footprints size={15}/>Visited</button>}
        <a className="map-link" href={mapsSearchUrl(place)} target="_blank" rel="noreferrer" aria-label={`Open ${place.name} in Google Maps`}><ExternalLink size={15}/></a>
      </div>
    </div>
  </article>
}
