import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Bookmark, Compass, UsersRound, UserRound, Map as MapIcon, Search,
  SlidersHorizontal, LogOut, Heart, UserPlus, Check, X, ArrowRight,
  Route, Clock3, MapPin, Sparkles, Settings2, CircleAlert, ArrowUp,
  ArrowDown, ArrowUpDown, Crosshair, Trash2, Navigation, IndianRupee,
  Edit3, Send, Globe, Bus, Train, Car
} from 'lucide-react'
import { api, API_BASE, clearSession, fetchWithFirebaseAuth, uploadTripPhoto } from './api.js'
import PlaceCard from './PlaceCard.jsx'
import MapView from './MapView.jsx'
import { auth, firebaseConfigured } from './firebase.js'
import {
  createUserWithEmailAndPassword, reload, sendEmailVerification,
  sendPasswordResetEmail, signInWithEmailAndPassword, signOut, updateProfile
} from 'firebase/auth'

const categoryLabels = value => (value || 'place').replace(/_/g, ' ')
const errorText = error => error?.message || 'Something went wrong. Please try again.'

export const TRANSPORT_MODES = [
  { id: 'bus', label: '🚌 PMPML Bus', short: 'Bus', icon: '🚌', defaultCost: 20 },
  { id: 'metro', label: '🚇 Pune Metro', short: 'Metro', icon: '🚇', defaultCost: 20 },
  { id: 'auto', label: '🛺 Auto Rickshaw', short: 'Auto', icon: '🛺', defaultCost: 30 },
  { id: 'taxi', label: '🚕 Cab / Taxi', short: 'Cab', icon: '🚕', defaultCost: 80 },
  { id: 'cab', label: '🚕 Cab / Taxi', short: 'Cab', icon: '🚕', defaultCost: 80 },
  { id: 'bike', label: '🏍️ Two-Wheeler', short: 'Bike', icon: '🏍️', defaultCost: 15 },
  { id: 'walk', label: '🚶 Walking', short: 'Walk', icon: '🚶', defaultCost: 0 },
  { id: 'car', label: '🚗 Car', short: 'Car', icon: '🚗', defaultCost: 40 },
  { id: 'other', label: '🚏 Transit', short: 'Transit', icon: '🚏', defaultCost: 20 },
]

export const getModeMeta = mode => {
  const key = String(mode || 'bus').toLowerCase()
  return TRANSPORT_MODES.find(m => m.id === key) || { id: key, label: `🚏 ${key || 'Transit'}`, short: key || 'Transit', icon: '🚏', defaultCost: 20 }
}

const PUNE_HUBS = [
  { id: 'upper-indira', label: '📍 Upper Indira Nagar', lat: 18.468369, lon: 73.863983, keywords: ['shani maruti', 'upper indira'] },
  { id: 'swargate', label: '🚌 Swargate', lat: 18.5018, lon: 73.8636, keywords: ['ghorpade udyan', 'swargate'] },
  { id: 'shivajinagar', label: '🚇 Shivajinagar', lat: 18.5308, lon: 73.8475, keywords: ['sawai gandharva', 'shivajinagar'] },
  { id: 'pune-station', label: '🚆 Pune Station', lat: 18.5289, lon: 73.8744, keywords: ['jayprakash narayan', 'pune railway', 'pune station'] },
  { id: 'shaniwar-wada', label: '🏰 Shaniwar Wada', lat: 18.5194, lon: 73.8553, keywords: ['shaniwar wada'] },
  { id: 'kothrud', label: '🌳 Kothrud', lat: 18.5060, lon: 73.8178, keywords: ['cafe durga', 'kothrud'] },
  { id: 'viman-nagar', label: '✈️ Viman Nagar', lat: 18.5654, lon: 73.9103, keywords: ['udaan biodiversity', 'viman nagar'] },
  { id: 'aga-khan', label: '🏛️ Aga Khan Palace', lat: 18.5524, lon: 73.9015, keywords: ['aga khan palace'] },
]

function haversineMeters(lat1, lon1, lat2, lon2) {
  const R = 6371000
  const dLat = (lat2 - lat1) * Math.PI / 180
  const dLon = (lon2 - lon1) * Math.PI / 180
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) * Math.sin(dLon / 2) ** 2
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

function resolveHubPlace(hub, places) {
  if (!places.length) return null
  for (const kw of hub.keywords) {
    const exact = places.find(p => p.name.toLowerCase().includes(kw) || (p.address && p.address.toLowerCase().includes(kw)))
    if (exact) return exact
  }
  let nearest = null
  let bestDist = Infinity
  for (const p of places) {
    if (!Number.isFinite(Number(p.latitude)) || !Number.isFinite(Number(p.longitude))) continue
    const d = haversineMeters(hub.lat, hub.lon, Number(p.latitude), Number(p.longitude))
    if (d < bestDist) { bestDist = d; nearest = p }
  }
  return nearest
}

function formatLegInstruction(leg) {
  if (leg.instruction && leg.instruction.trim()) return leg.instruction.trim()
  if (leg.notes && leg.notes.trim()) return leg.notes.trim()
  const meta = getModeMeta(leg.mode)
  const fare = Number(leg.cost_inr ?? 0)
  return `Take ${meta.short} from ${leg.from_name || 'Start'} (₹${fare} fare) to reach ${leg.to_name || 'Next stop'}`
}

function normalizeTripForUI(trip) {
  const stops = Array.isArray(trip.stops) ? trip.stops : []
  let distMeters = Number(trip.route_distance_meters)
  if (!Number.isFinite(distMeters) || distMeters <= 0) {
    let calc = 0
    for (let i = 1; i < stops.length; i++) {
      calc += haversineMeters(Number(stops[i - 1].latitude), Number(stops[i - 1].longitude), Number(stops[i].latitude), Number(stops[i].longitude)) * 1.25
    }
    distMeters = Math.max(500, Math.round(calc || 1500))
  }
  let durSeconds = Number(trip.route_duration_seconds)
  if (!Number.isFinite(durSeconds) || durSeconds <= 0) {
    durSeconds = Math.round(distMeters / 6.1)
  }
  const rawLegs = Array.isArray(trip.legs) && trip.legs.length > 0
    ? trip.legs
    : stops.slice(0, -1).map((from, idx) => {
        const to = stops[idx + 1]
        const segKm = Math.max(0.5, (haversineMeters(Number(from.latitude), Number(from.longitude), Number(to.latitude), Number(to.longitude)) * 1.25) / 1000)
        const mode = trip.transport_mode === 'metered_auto' ? 'auto' : trip.transport_mode === 'metered_taxi' ? 'taxi' : 'bus'
        const cost = trip.estimated_transport_cost_inr != null ? Math.round(Number(trip.estimated_transport_cost_inr) / Math.max(1, stops.length - 1)) : 20
        return {
          from_place_id: String(from.id),
          to_place_id: String(to.id),
          from_name: from.name,
          to_name: to.name,
          mode,
          cost_inr: cost,
          distance_km: Number(segKm.toFixed(1)),
          notes: `Take ${getModeMeta(mode).short} from ${from.name} to ${to.name} (₹${cost} fare)`,
        }
      })

  const legs = rawLegs.map(l => ({
    ...l,
    mode: l.mode || 'bus',
    cost_inr: Number(l.cost_inr ?? 0),
    instruction: formatLegInstruction(l),
  }))

  const legsSum = legs.reduce((s, l) => s + Number(l.cost_inr || 0), 0)
  const estCost = trip.estimated_transport_cost_inr != null ? Number(trip.estimated_transport_cost_inr) : legsSum
  const actualCost = trip.actual_transport_cost_inr != null ? Number(trip.actual_transport_cost_inr) : null
  const otherCost = Number(trip.other_costs_inr || 0)
  const totalCost = (trip.total_cost_inr != null ? Number(trip.total_cost_inr) : ((actualCost ?? estCost) + otherCost))

  return {
    ...trip,
    stops,
    legs,
    route_distance_meters: distMeters,
    route_duration_seconds: durSeconds,
    estimated_transport_cost_inr: estCost,
    actual_transport_cost_inr: actualCost,
    other_costs_inr: otherCost,
    total_cost_inr: totalCost,
  }
}

function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login')
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [pendingFirebaseUser, setPendingFirebaseUser] = useState(null)

  async function submit(event) {
    event.preventDefault()
    setError(''); setNotice(''); setBusy(true)
    try {
      if (!firebaseConfigured) throw new Error('Firebase is not configured. Check the frontend .env.local settings and restart Vite.')
      if (mode === 'register') {
        const credential = await createUserWithEmailAndPassword(auth, email.trim(), password)
        if (displayName.trim()) await updateProfile(credential.user, { displayName: displayName.trim() })
        await sendEmailVerification(credential.user)
        setPendingFirebaseUser(credential.user)
        setNotice('Firebase accepted the verification email request. Open that email, verify your address, then return here and check again.')
      } else {
        const credential = await signInWithEmailAndPassword(auth, email.trim(), password)
        await reload(credential.user)
        if (!credential.user.emailVerified) {
          setPendingFirebaseUser(credential.user)
          setNotice('This account is still waiting for email verification. Verify your inbox, then check again here.')
        } else await onAuthenticated(credential.user)
      }
    } catch (e) {
      const code = e?.code || ''
      const messages = {
        'auth/email-already-in-use': 'An account already exists for this email. Sign in, or use password reset if needed.',
        'auth/invalid-credential': 'Firebase did not accept that email and password. Use “Forgot password?” to set a new Firebase password.',
        'auth/user-not-found': 'No Firebase account was found for that email. Check the address or create an account.',
        'auth/wrong-password': 'Firebase did not accept that password. Use “Forgot password?” to set a new Firebase password.',
        'auth/invalid-email': 'Check the email address and try again.',
        'auth/weak-password': 'Choose a stronger password (at least 12 characters).',
        'auth/too-many-requests': 'Too many attempts. Wait a little and try again.',
      }
      const rawMessage = errorText(e)
      const message = messages[code] || (
        mode === 'login' && /^not found$/i.test(rawMessage)
          ? 'Firebase could not match this sign-in attempt. Check the email, or use “Forgot password?” to set a Firebase password.'
          : rawMessage
      )
      setError(message)
    } finally { setBusy(false) }
  }

  async function resetPassword() {
    if (!email.trim()) { setError('Enter your email address first.'); return }
    setBusy(true); setError(''); setNotice('')
    try {
      await sendPasswordResetEmail(auth, email.trim())
      setNotice('If this email belongs to an account, Firebase accepted a password reset email request.')
    } catch (e) { setError(errorText(e)) }
    finally { setBusy(false) }
  }

  async function resendFirebaseVerification() {
    if (!pendingFirebaseUser) return
    setBusy(true); setError(''); setNotice('')
    try { await sendEmailVerification(pendingFirebaseUser); setNotice('Firebase accepted the verification email request. Check your inbox and spam folder.') }
    catch (e) { setError(errorText(e)) }
    finally { setBusy(false) }
  }

  async function checkFirebaseVerification() {
    if (!pendingFirebaseUser) return
    setBusy(true); setError(''); setNotice('')
    try {
      await reload(pendingFirebaseUser)
      if (!pendingFirebaseUser.emailVerified) { setNotice('Firebase still reports this email as unverified. Open the verification link first, then try again.'); return }
      await pendingFirebaseUser.getIdToken(true)
      await onAuthenticated(pendingFirebaseUser)
      setPendingFirebaseUser(null)
    } catch (e) { setError(errorText(e)) }
    finally { setBusy(false) }
  }

  return <main className="auth-page">
    <div className="auth-scene"><span className="auth-orb orb-one"/><span className="auth-orb orb-two"/><div className="auth-brand"><span className="brand-glyph">f</span> traveling<span>Fox</span></div><div className="auth-copy"><div className="eyebrow"><span/> THE CITY, A LITTLE CLOSER</div><h1>Find your<br/><em>Pune kind of day.</em></h1><p>Good places, step-by-step transit routes, and the travelers you want to share them with.</p><div className="auth-place-note"><span className="note-line"/><span>Local finds, from 2,326 real Pune places.</span></div></div><div className="auth-scene-footer">A travel discovery & route hub for Pune</div></div>
    <section className="auth-card">
      <div className="mobile-brand"><span className="brand-glyph">f</span> traveling<span>Fox</span></div>
      <div className="auth-kicker">YOUR NEXT DAY OUT</div><h2>{mode === 'login' ? 'Welcome back' : 'Make a little room to roam'}</h2>
      <p className="auth-subtitle">{mode === 'login' ? 'Sign in to pick up where you left off.' : 'Create your account and make Pune yours.'}</p>
      {pendingFirebaseUser ? <div className="verification-pending-panel"><h3>Verify your email</h3><p>We’ll unlock your Pune feed after Firebase confirms this address.</p><button type="button" className="primary-button" disabled={busy} onClick={checkFirebaseVerification}>{busy ? 'Checking…' : 'I verified my email'}</button><button type="button" className="outline-button" disabled={busy} onClick={resendFirebaseVerification}>Resend verification email</button><button type="button" className="text-button" onClick={() => { setPendingFirebaseUser(null); setNotice(''); setMode('login') }}>Back to sign in</button></div> : <form onSubmit={submit} className="auth-form">
        {mode === 'register' && <label>Your name<input autoComplete="name" required minLength={2} maxLength={80} value={displayName} onChange={e => setDisplayName(e.target.value)} placeholder="How should we call you?"/></label>}
        <label>Email address<input autoComplete="email" type="email" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com"/></label>
        <label>Password<input autoComplete={mode === 'login' ? 'current-password' : 'new-password'} type="password" required minLength={mode === 'register' ? 12 : 1} value={password} onChange={e => setPassword(e.target.value)} placeholder={mode === 'register' ? 'At least 12 characters' : 'Your password'}/></label>
        {error && <div className="form-error"><CircleAlert size={15}/>{error}</div>}
        {notice && <div className="verification-success"><Check size={17}/><span>{notice}</span></div>}
        <button className="primary-button wide" disabled={busy}>{busy ? 'One moment…' : mode === 'login' ? 'Sign in' : 'Create account'}<ArrowRight size={16}/></button>
      </form>}
      {mode === 'login' && <button className="text-button resend-login" disabled={busy} onClick={resetPassword}>Forgot password?</button>}
      <div className="auth-switch">{mode === 'login' ? 'New around here?' : 'Already have an account?'} <button onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); setNotice('') }}>{mode === 'login' ? 'Create an account' : 'Sign in'}</button></div>
    </section>
  </main>
}

function Onboarding({ token, existing, onDone, onCancel }) {
  const [categories, setCategories] = useState([])
  const [selected, setSelected] = useState([])
  const [style, setStyle] = useState('')
  const [pace, setPace] = useState('')
  const [budget, setBudget] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api('/api/onboarding/categories', { token }).then(setCategories).catch(e => setError(errorText(e)))
    if (existing) api('/api/me/preferences', { token }).then(p => { setSelected(p.categories || []); setStyle(p.travel_style || ''); setPace(p.preferred_pace || ''); setBudget(p.budget_preference || '') }).catch(e => setError(errorText(e)))
  }, [token, existing])

  function toggle(category) { setSelected(items => items.includes(category) ? items.filter(item => item !== category) : [...items, category]) }

  async function save(skip = false) {
    setBusy(true); setError('')
    try {
      await api('/api/me/preferences', { token, method: 'PUT', body: { categories: skip ? [] : selected, travel_style: skip ? null : style || null, preferred_pace: skip ? null : pace || null, budget_preference: skip ? null : budget || null } })
      const user = await api('/api/auth/me', { token }); onDone(user)
    } catch (e) { setError(errorText(e)) } finally { setBusy(false) }
  }

  return <main className="onboarding-page"><header className="onboard-header"><a className="brand" href="#"><span className="brand-glyph">f</span> traveling<span>Fox</span></a>{existing && <button className="ghost-button" onClick={onCancel}>Back to profile</button>}</header><section className="onboard-card"><div className="onboard-progress"><span>YOUR PUNE PROFILE</span><span>01 <i/> 01</span></div><h1>{existing ? 'Tune your kind of day.' : 'What do you like to find?'}</h1><p className="onboard-intro">A few little preferences help us bring the right Pune places closer. You can skip anything and change this later.</p><div className="pref-section"><div className="pref-title"><span>01</span><div><b>Pick a few interests</b><small>Categories come from the places in your Pune guide.</small></div></div>{categories.length ? <div className="interest-grid">{categories.map(item => <button key={item.category} className={`interest-chip ${selected.includes(item.category) ? 'selected' : ''}`} onClick={() => toggle(item.category)}><span>{categoryLabels(item.category)}</span><small>{item.place_count} places</small>{selected.includes(item.category) && <Check size={14}/>}</button>)}</div> : <div className="subtle-loading">Loading Pune categories…</div>}</div><div className="pref-row"><div className="pref-section compact-pref"><div className="pref-title"><span>02</span><div><b>Your travel style</b><small>Who’s usually with you?</small></div></div><div className="choice-row">{[['solo','Solo'],['friends','Friends'],['family','Family'],['couple','Couple']].map(([value,label]) => <button key={value} className={style === value ? 'choice selected' : 'choice'} onClick={() => setStyle(style === value ? '' : value)}>{label}</button>)}</div></div><div className="pref-section compact-pref"><div className="pref-title"><span>03</span><div><b>Preferred pace</b><small>How full should the day feel?</small></div></div><div className="choice-row">{[['relaxed','Unhurried'],['packed','A full day']].map(([value,label]) => <button key={value} className={pace === value ? 'choice selected' : 'choice'} onClick={() => setPace(pace === value ? '' : value)}>{label}</button>)}</div></div></div><div className="pref-section budget-pref"><div className="pref-title"><span>04</span><div><b>Budget feel <i>Optional</i></b><small>Only a rough preference.</small></div></div><div className="choice-row">{[['low','Keep it light'],['moderate','A little of both'],['high','Treat ourselves']].map(([value,label]) => <button key={value} className={budget === value ? 'choice selected' : 'choice'} onClick={() => setBudget(budget === value ? '' : value)}>{label}</button>)}</div></div>{error && <div className="form-error"><CircleAlert size={15}/>{error}</div>}<div className="onboard-footer"><button className="text-button" disabled={busy} onClick={() => save(true)}>Skip for now</button><button className="primary-button" disabled={busy} onClick={() => save(false)}>{busy ? 'Saving…' : existing ? 'Save preferences' : 'Make it mine'}<ArrowRight size={16}/></button></div></section></main>
}

function ProtectedRoutePhoto({ photo, token }) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    let objectUrl = ''
    let cancelled = false
    fetchWithFirebaseAuth(`${API_BASE}${photo.url}`, { headers: { Accept: photo.content_type } }, auth, fetch, token)
      .then(response => response.ok ? response.blob() : Promise.reject(new Error('Photo unavailable')))
      .then(blob => { if (!cancelled) { objectUrl = URL.createObjectURL(blob); setSrc(objectUrl) } })
      .catch(() => { if (!cancelled) setSrc('') })
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [photo.id, photo.url, photo.content_type, token])
  return <figure className="route-photo">{src ? <img src={src} alt={photo.caption || `Photo shared by ${photo.attribution}`}/> : <div className="route-photo-placeholder">Loading shared photo…</div>}<figcaption>{photo.caption ? `${photo.caption} · ` : ''}Photo by {photo.attribution} · {photo.license || 'All rights reserved'}</figcaption></figure>
}

function MiniRouteMap({ geometry }) {
  const coordinates = geometry?.type === 'LineString' ? geometry.coordinates : []
  if (!coordinates || coordinates.length < 2) return null
  const xs = coordinates.map(point => Number(point[0])), ys = coordinates.map(point => Number(point[1]))
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys)
  const width = maxX - minX || 1, height = maxY - minY || 1
  const points = coordinates.map(([x, y]) => `${5 + ((x - minX) / width) * 90},${35 - ((y - minY) / height) * 30}`).join(' ')
  return <svg className="mini-route-map" viewBox="0 0 100 40" role="img" aria-label="Saved road route map"><polyline points={points}/><circle cx={points.split(' ')[0].split(',')[0]} cy={points.split(' ')[0].split(',')[1]} r="2.5"/><circle cx={points.split(' ').at(-1).split(',')[0]} cy={points.split(' ').at(-1).split(',')[1]} r="2.5"/></svg>
}

function TripCard({
  trip: rawTrip,
  onLike,
  onSave,
  onOpen,
  onReact,
  onEdit,
  onDelete,
  onFollow,
  isFollowingAuthor,
  onPublish,
  onStatusChange,
  onSaveActualCost,
  actualDraftValue,
  onActualDraftChange,
  token,
  currentUserId,
}) {
  const trip = useMemo(() => normalizeTripForUI(rawTrip), [rawTrip])
  const stops = trip.stops || []
  const legs = trip.legs || []
  const isAuthor = currentUserId != null && (trip.owner_id === currentUserId || (!trip.is_demo && !trip.owner_id))
  const distKm = (Number(trip.route_distance_meters) / 1000).toFixed(1)
  const durMin = Math.max(1, Math.round(Number(trip.route_duration_seconds) / 60))
  const transportCost = trip.actual_transport_cost_inr != null ? trip.actual_transport_cost_inr : trip.estimated_transport_cost_inr
  const otherCost = trip.other_costs_inr
  const totalCost = trip.total_cost_inr

  return (
    <article className="trip-card">
      <div className="trip-card-top">
        <div className="trip-author">
          <span className="mini-avatar">{(trip.owner_name || 'T').slice(0, 1).toUpperCase()}</span>
          <div>
            <b>{trip.owner_name || 'Pune Traveler'}</b>
            <small>{trip.is_demo ? 'Sample Pune explorer' : isAuthor ? 'You (Author)' : 'Community traveler'}</small>
          </div>
          {onFollow && !isAuthor && trip.owner_id && (
            <button
              type="button"
              className={`inline-follow-btn ${isFollowingAuthor ? 'following' : ''}`}
              onClick={onFollow}
            >
              {isFollowingAuthor ? <><Check size={11} /> Following</> : <><UserPlus size={11} /> Follow</>}
            </button>
          )}
        </div>
        <div className="trip-tags-top">
          {trip.fit_label && <span className="fit-pill">{trip.fit_label}</span>}
          {trip.visibility && <span className={`visibility-pill ${trip.visibility}`}>{trip.visibility}</span>}
          <span className={`trip-status ${trip.status}`}>
            {trip.status === 'completed' ? 'Completed' : trip.status === 'wishlisted' ? 'Wishlist' : 'Planned'}
          </span>
        </div>
      </div>

      <div className="trip-copy">
        {trip.is_demo && <div className="trip-demo-label"><span><Sparkles size={12} /> SAMPLE COMMUNITY ROUTE</span></div>}
        <h3>{trip.title}</h3>
        <p>{trip.description || `Pune route (${distKm} km, ₹${Math.round(totalCost)})`}</p>

        {/* Uniform Metrics Strip — Zero Nulls */}
        <div className="trip-metrics-strip">
          <span><Route size={13} /> <b>{distKm} km</b></span>
          <span><Clock3 size={13} /> <b>~{durMin} min</b></span>
          <span><IndianRupee size={13} /> <b>₹{Math.round(totalCost)}</b> total</span>
          <span><MapPin size={13} /> <b>{stops.length}</b> stops</span>
        </div>

        {/* Detailed Step-by-Step Transport Navigation */}
        <div className="trip-legs-card">
          <div className="trip-legs-card-header">
            <Navigation size={12} />
            <span>Step-by-step transport navigation ({legs.length} {legs.length === 1 ? 'step' : 'steps'})</span>
          </div>
          <div className="trip-legs-timeline">
            {legs.map((leg, idx) => {
              const meta = getModeMeta(leg.mode)
              return (
                <div className="trip-leg-step-row" key={idx}>
                  <span className="leg-step-num">{idx + 1}</span>
                  <div className="leg-step-body">
                    <div className="leg-step-top">
                      <span className="leg-bubble-badge">{meta.icon} {meta.short}</span>
                      <span className="leg-bubble-path">{leg.from_name} ➔ {leg.to_name}</span>
                      <span className="leg-bubble-fare">₹{Math.round(Number(leg.cost_inr || 0))}</span>
                    </div>
                    <div className="leg-step-instruction">{leg.instruction}</div>
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        {/* Cost Summary Bar */}
        <div className="trip-expense-summary-bar">
          <span><IndianRupee size={13} /> Total Cost: <b>₹{Math.round(totalCost)}</b></span>
          <small>
            {trip.actual_transport_cost_inr != null ? `Actual Paid ₹${Math.round(trip.actual_transport_cost_inr)}` : `Est. Transit ₹${Math.round(transportCost)}`}
            {otherCost > 0 ? ` + Misc ₹${Math.round(otherCost)}` : ''}
            {` · ${distKm} km`}
          </small>
        </div>
      </div>

      <MiniRouteMap geometry={trip.route_geometry} />

      <div className="trip-route-list">
        {stops.map((stop, i) => (
          <div className="trip-stop" key={`${stop.id}-${stop.stop_order ?? i}`}>
            <span className={`trip-dot ${stop.stop_type || (i === 0 ? 'start' : i === stops.length - 1 ? 'end' : 'intermediate')}`}>
              {i === 0 ? 'A' : i === stops.length - 1 ? 'B' : i}
            </span>
            <div>
              <b>{stop.name}</b>
              <small>{i === 0 ? 'Start' : i === stops.length - 1 ? 'Destination' : `Stop ${i}`} · {categoryLabels(stop.category)}</small>
            </div>
          </div>
        ))}
        {stops.length === 0 && <span className="no-stops">No place sequence recorded.</span>}
      </div>

      {Boolean(trip.photos?.length) && (
        <div className="route-photos">
          {trip.photos.map(photo => <ProtectedRoutePhoto key={photo.id} photo={photo} token={token} />)}
        </div>
      )}

      {onStatusChange && (
        <div className="saved-trip-editor">
          <label>Status
            <select value={trip.status} onChange={e => onStatusChange(e.target.value)}>
              <option value="wishlisted">Wishlist</option>
              <option value="planned">Planned</option>
              <option value="completed">Completed</option>
            </select>
          </label>
          <label>Actual transit fare (₹)
            <input
              type="number"
              min="0"
              value={actualDraftValue ?? trip.actual_transport_cost_inr ?? ''}
              onChange={e => onActualDraftChange(e.target.value)}
              placeholder={String(Math.round(trip.estimated_transport_cost_inr))}
            />
          </label>
          <button type="button" className="outline-button" onClick={onSaveActualCost}>Save cost</button>
        </div>
      )}

      <div className="trip-actions">
        {onLike && (
          <button className={`like-button ${trip.liked_by_me ? 'liked' : ''}`} onClick={onLike}>
            <Heart size={15} fill={trip.liked_by_me ? 'currentColor' : 'none'} />
            {trip.like_count || 0}
          </button>
        )}
        {onReact && ['heart', 'fire', 'clap'].map(reaction => (
          <button
            key={reaction}
            className={`route-reaction ${trip.my_reaction === reaction ? 'selected' : ''}`}
            onClick={() => onReact(reaction)}
            title={`${reaction} reaction`}
          >
            {reaction === 'heart' ? '❤️' : reaction === 'fire' ? '🔥' : '👏'} {trip.reactions?.[reaction] || 0}
          </button>
        ))}
        {onOpen && (
          <button className="small-action plan-to-action" onClick={onOpen} title="Load into Route Planner and customize">
            <MapIcon size={13} /> Use & Customize
          </button>
        )}
        {onSave && (
          <button className="small-action" onClick={onSave} title="Save a private copy to Saved">
            <Bookmark size={13} /> Save Copy
          </button>
        )}
        {onPublish && trip.visibility === 'private' && trip.status !== 'wishlisted' && (
          <button className="small-action plan-to-action" onClick={onPublish} title="Post to Community Routes">
            <Globe size={13} /> Post to Routes
          </button>
        )}
        {onEdit && (
          <button className="small-action edit-btn" onClick={onEdit} title="Modify route legs, stops or expenses">
            <Edit3 size={13} /> Modify
          </button>
        )}
        {onDelete && (
          <button className="small-action delete-btn" onClick={onDelete} title="Delete this route">
            <Trash2 size={13} /> Delete
          </button>
        )}
      </div>
    </article>
  )
}

function FriendSuggestions({ people = [], addingId, onAdd }) {
  if (!people.length) return null
  return <section className="friend-suggestions"><header><div><span className="section-label">SAMPLE TRAVELERS</span><h3>Demo explorers for Friends feed</h3><p>Add a demo friend to see their itineraries in your Friends-only view.</p></div></header><div className="suggestion-grid">{people.map(person => <div className="suggestion-card" key={person.id}><span className="person-avatar">{person.display_name.slice(0, 1)}</span><div><b>{person.display_name}</b><small>{person.travel_style ? `${person.travel_style} · ` : ''}{person.preferred_pace || 'explorer'}</small><span className="demo-badge">Sample explorer</span></div><button className="primary-button" disabled={addingId === person.id} onClick={() => onAdd(person)}>{addingId === person.id ? 'Adding…' : <><UserPlus size={14}/>Add friend</>}</button></div>)}</div></section>
}

function PlaceSearchSelect({ label, value, coords, onChange, onClear, onUseGeolocation, geoLoading, places = [], placeholder = 'Search place or neighborhood...' }) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const wrapperRef = useRef(null)

  useEffect(() => {
    function handleClickOutside(e) {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  const selectedPlace = useMemo(() => places.find(p => p.id === value), [places, value])
  const filtered = useMemo(() => {
    if (!search.trim()) return places.slice(0, 40)
    const q = search.toLowerCase()
    return places.filter(p =>
      p.name.toLowerCase().includes(q) ||
      (p.address && p.address.toLowerCase().includes(q)) ||
      (p.category && p.category.toLowerCase().includes(q))
    ).slice(0, 40)
  }, [places, search])

  const displayTitle = coords ? (coords.name || 'Current Location') : selectedPlace ? selectedPlace.name : ''

  return (
    <div className="search-select-wrapper" ref={wrapperRef}>
      {label && <label className="field-label">{label}</label>}
      <div className="search-select-box">
        {displayTitle && !open ? (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
            <span style={{ fontSize: '11px', fontWeight: 600, color: '#20342b', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {coords ? '📍 ' : ''}{displayTitle}
            </span>
            <button type="button" className="search-clear-btn" onClick={() => { onClear(); setSearch('') }} title="Clear selection">
              <X size={14} />
            </button>
          </div>
        ) : (
          <>
            <Search size={14} color="#78907b" style={{ flex: 'none' }} />
            <input
              value={search}
              onChange={e => { setSearch(e.target.value); setOpen(true) }}
              onFocus={() => setOpen(true)}
              placeholder={placeholder}
            />
            {onUseGeolocation && (
              <button type="button" className="geolocation-btn" onClick={onUseGeolocation} disabled={geoLoading} title="Use my current location">
                <Crosshair size={15} />
              </button>
            )}
          </>
        )}
      </div>
      {open && (
        <div className="search-dropdown">
          {onUseGeolocation && (
            <div className="search-option" onClick={() => { onUseGeolocation(); setOpen(false); setSearch('') }} style={{ background: '#edf4eb', borderBottom: '1px solid #d5e4d2' }}>
              <b style={{ color: '#285c3e', display: 'flex', alignItems: 'center', gap: '5px' }}>
                <Crosshair size={13} /> {geoLoading ? 'Detecting current position…' : 'Use Current Location'}
              </b>
              <small>GPS browser location</small>
            </div>
          )}
          {filtered.length === 0 ? (
            <div style={{ padding: '8px 10px', fontSize: '10px', color: '#999' }}>No places match "{search}"</div>
          ) : (
            filtered.map(p => (
              <div key={p.id} className={`search-option ${p.id === value ? 'active' : ''}`} onClick={() => { onChange(p.id); setOpen(false); setSearch('') }}>
                <b>{p.name}</b>
                <small>{categoryLabels(p.category)} {p.address ? `· ${p.address}` : ''}</small>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  )
}

function PostRouteModal({ open, onClose, places, token, onPublished, initialOrigin = '', initialDestination = '', initialStops = [] }) {
  const [startId, setStartId] = useState(initialOrigin)
  const [endId, setEndId] = useState(initialDestination)
  const [midStopId, setMidStopId] = useState(initialStops[0] || '')
  const [title, setTitle] = useState('')
  const [story, setStory] = useState('')
  const [status, setStatus] = useState('completed')
  const [visibility, setVisibility] = useState('public')
  const [otherCost, setOtherCost] = useState(0)
  const [legs, setLegs] = useState([])
  const [photoFile, setPhotoFile] = useState(null)
  const [photoCaption, setPhotoCaption] = useState('')
  const [previewInfo, setPreviewInfo] = useState(null)
  const [loadingRoute, setLoadingRoute] = useState(false)
  const [saving, setSaving] = useState(false)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (!open) return
    setStartId(initialOrigin || '')
    setEndId(initialDestination || '')
    setMidStopId(initialStops[0] || '')
    setErr('')
  }, [open, initialOrigin, initialDestination, initialStops])

  const stopIdsList = useMemo(() => {
    const ids = [startId, midStopId, endId].filter(Boolean)
    return [...new Set(ids)]
  }, [startId, midStopId, endId])

  useEffect(() => {
    if (!open || !startId || !endId || startId === endId) {
      setPreviewInfo(null)
      setLegs([])
      return
    }
    let cancelled = false
    setLoadingRoute(true)
    setErr('')
    api('/api/routes/itinerary', {
      token,
      method: 'POST',
      body: { origin_id: startId, destination_id: endId, stop_ids: midStopId && midStopId !== startId && midStopId !== endId ? [midStopId] : [] },
    })
      .then(res => {
        if (cancelled) return
        setPreviewInfo(res)
        const suggested = res?.transport_estimates?.suggested_plans?.[0]?.legs
        if (suggested && suggested.length === res.stops.length - 1) {
          setLegs(suggested.map(l => ({
            from_place_id: l.from_place_id || '',
            to_place_id: l.to_place_id || '',
            from_name: l.from_name,
            to_name: l.to_name,
            mode: l.mode || 'bus',
            cost_inr: String(l.cost_inr ?? 20),
            notes: l.notes || l.instruction || '',
          })))
        } else {
          setLegs(res.stops.slice(0, -1).map((from, i) => {
            const to = res.stops[i + 1]
            return {
              from_place_id: from.id,
              to_place_id: to.id,
              from_name: from.name,
              to_name: to.name,
              mode: 'bus',
              cost_inr: '20',
              notes: `Take PMPML bus from ${from.name} to ${to.name} (₹20 fare)`,
            }
          }))
        }
        if (!title.trim() && res.stops.length >= 2) {
          setTitle(`${res.stops[0].name} to ${res.stops.at(-1).name}`)
        }
      })
      .catch(e => { if (!cancelled) setErr(errorText(e)) })
      .finally(() => { if (!cancelled) setLoadingRoute(false) })
    return () => { cancelled = true }
  }, [open, startId, midStopId, endId, token])

  if (!open) return null

  const legSum = legs.reduce((s, l) => s + (Number(l.cost_inr) || 0), 0)
  const totalCost = legSum + Number(otherCost || 0)

  async function handlePublish(e) {
    e.preventDefault()
    if (!previewInfo || stopIdsList.length < 2) {
      setErr('Choose a valid start and destination first.')
      return
    }
    setSaving(true)
    setErr('')
    try {
      const preparedLegs = legs.map(l => ({
        ...l,
        cost_inr: Number(l.cost_inr || 0),
        notes: l.notes?.trim() || `Take ${getModeMeta(l.mode).short} from ${l.from_name} to ${l.to_name} (₹${Number(l.cost_inr || 0)} fare)`,
      }))
      const modes = new Set(preparedLegs.map(l => l.mode))
      const transportMode = modes.size > 1 ? 'multi_modal' : modes.has('auto') ? 'metered_auto' : modes.has('taxi') ? 'metered_taxi' : 'pmpml_bus'
      const created = await api('/api/trips', {
        token,
        method: 'POST',
        body: {
          title: title.trim() || `${previewInfo.stops[0].name} to ${previewInfo.stops.at(-1).name}`,
          description: story.trim() || `Shared Pune route (${(previewInfo.route.distance_meters / 1000).toFixed(1)} km, ₹${totalCost}).`,
          visibility,
          status,
          place_ids: stopIdsList,
          transport_mode: transportMode,
          estimated_transport_cost_inr: legSum,
          actual_transport_cost_inr: status === 'completed' ? legSum : null,
          other_costs_inr: Number(otherCost || 0),
          fare_estimate_source: 'Community traveler route post',
          legs: preparedLegs,
        },
      })
      if (photoFile && visibility !== 'private') {
        await uploadTripPhoto(`/api/trips/${created.id}/photos`, photoFile, photoCaption, token).catch(() => {})
      }
      onPublished(created)
      onClose()
    } catch (e2) {
      setErr(errorText(e2))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <span className="section-label">SHARE WITH TRAVELERS</span>
            <h2>Post a Pune Route</h2>
          </div>
          <button type="button" className="search-clear-btn" onClick={onClose}><X size={18} /></button>
        </div>
        <form onSubmit={handlePublish} className="modal-body">
          <div className="modal-two-col">
            <PlaceSearchSelect
              label="START LOCATION"
              value={startId}
              places={places}
              onChange={setStartId}
              onClear={() => setStartId('')}
              placeholder="e.g. Upper Indira Nagar / Shani Maruti..."
            />
            <PlaceSearchSelect
              label="DESTINATION"
              value={endId}
              places={places.filter(p => p.id !== startId)}
              onChange={setEndId}
              onClear={() => setEndId('')}
              placeholder="e.g. Shivajinagar / Shaniwar Wada..."
            />
          </div>
          <PlaceSearchSelect
            label="TRANSIT HUB / STOP IN BETWEEN (OPTIONAL)"
            value={midStopId}
            places={places.filter(p => p.id !== startId && p.id !== endId)}
            onChange={setMidStopId}
            onClear={() => setMidStopId('')}
            placeholder="e.g. Swargate, Deccan, Bund Garden..."
          />

          {loadingRoute && <div className="route-progress"><span className="spinner" /> Verifying road route & suggesting fares…</div>}
          {err && <div className="form-error"><CircleAlert size={15} /> {err}</div>}

          {previewInfo && (
            <>
              <div className="route-metrics">
                <span><Route size={15} /> <b>{(previewInfo.route.distance_meters / 1000).toFixed(1)} km</b></span>
                <span><Clock3 size={15} /> ~{Math.round(previewInfo.route.duration_seconds / 60)} min</span>
                <span><IndianRupee size={15} /> <b>₹{totalCost}</b> total</span>
              </div>

              <div className="route-leg-editor">
                <div><b>Step-by-step transport navigation</b><small>Tell travelers exactly which bus, metro, or auto to take and the fare.</small></div>
                {legs.map((leg, idx) => (
                  <div className="route-leg-row" key={`${leg.from_place_id}-${leg.to_place_id}`}>
                    <div className="route-leg-endpoints"><b>{leg.from_name}</b> <ArrowRight size={12} /> <b>{leg.to_name}</b></div>
                    <select value={leg.mode} onChange={e => setLegs(rows => rows.map((r, i) => i === idx ? { ...r, mode: e.target.value } : r))}>
                      <option value="bus">🚌 PMPML Bus</option>
                      <option value="metro">🚇 Pune Metro</option>
                      <option value="auto">🛺 Auto Rickshaw</option>
                      <option value="taxi">🚕 Cab / Taxi</option>
                      <option value="walk">🚶 Walk</option>
                      <option value="bike">🏍️ Two-Wheeler</option>
                    </select>
                    <label>Fare (₹)
                      <input type="number" min="0" value={leg.cost_inr} onChange={e => setLegs(rows => rows.map((r, i) => i === idx ? { ...r, cost_inr: e.target.value } : r))} />
                    </label>
                    <input value={leg.notes} onChange={e => setLegs(rows => rows.map((r, i) => i === idx ? { ...r, notes: e.target.value } : r))} placeholder="e.g. Take Bus 24 from Upper stop (₹20)" />
                  </div>
                ))}
                <strong>Transit Total: ₹{legSum}</strong>
              </div>

              <div className="modal-two-col">
                <label className="modal-field">Route Title
                  <input required minLength={2} maxLength={140} value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. Upper Indira Nagar to Shivajinagar via Swargate" />
                </label>
                <label className="modal-field">Parking / Misc Cost (₹)
                  <input type="number" min="0" value={otherCost} onChange={e => setOtherCost(Math.max(0, Number(e.target.value)))} />
                </label>
              </div>
              <label className="modal-field">Traveler Tips & Description
                <textarea rows={2} value={story} onChange={e => setStory(e.target.value)} placeholder="Share timings, stop landmarks, or tips for other travelers..." />
              </label>
              <div className="modal-two-col">
                <label className="modal-field">Trip Status
                  <select value={status} onChange={e => setStatus(e.target.value)}>
                    <option value="completed">Completed Journey</option>
                    <option value="planned">Planned Route</option>
                  </select>
                </label>
                <label className="modal-field">Who can see this
                  <select value={visibility} onChange={e => setVisibility(e.target.value)}>
                    <option value="public">Everyone (Public Routes)</option>
                    <option value="followers">Followers Only</option>
                    <option value="friends">Friends Only</option>
                  </select>
                </label>
              </div>
              <label className="route-photo-picker">Attach a photo (optional, JPEG/PNG/WebP · max 8 MB)
                <input type="file" accept="image/jpeg,image/png,image/webp" onChange={e => {
                  const file = e.target.files?.[0]
                  if (file && file.size <= 8 * 1024 * 1024) setPhotoFile(file)
                }} />
              </label>
              {photoFile && <input className="modal-caption-input" value={photoCaption} onChange={e => setPhotoCaption(e.target.value)} placeholder="Photo caption (optional)" />}
            </>
          )}

          <div className="modal-footer">
            <button type="button" className="outline-button" onClick={onClose}>Cancel</button>
            <button type="submit" className="primary-button" disabled={saving || loadingRoute || !previewInfo}>
              <Send size={14} /> {saving ? 'Publishing…' : 'Publish Route'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default function App() {
  const [token, setToken] = useState('')
  const [user, setUser] = useState(null)
  const [authLoading, setAuthLoading] = useState(true)
  const [screen, setScreen] = useState('explore')
  const [returnScreen, setReturnScreen] = useState('profile')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const [places, setPlaces] = useState([])
  const [availableCategories, setAvailableCategories] = useState([])
  const [placesLoading, setPlacesLoading] = useState(false)
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const [tag, setTag] = useState('')

  const [saved, setSaved] = useState(new Set())
  const [savedPlaces, setSavedPlaces] = useState([])
  const [savedTab, setSavedTab] = useState('trips') // 'trips' | 'places'
  const [savedTripFilter, setSavedTripFilter] = useState('all')
  const [visits, setVisits] = useState([])
  const [feed, setFeed] = useState([])

  const [communityRoutes, setCommunityRoutes] = useState([])
  const [communityPeople, setCommunityPeople] = useState([])
  const [communityQuery, setCommunityQuery] = useState('')
  const [communityLoading, setCommunityLoading] = useState(false)

  // Start -> End Route Finder State (shared in Routes feed & Planner)
  const [findOriginId, setFindOriginId] = useState('')
  const [findDestId, setFindDestId] = useState('')
  const [findResults, setFindResults] = useState(null)
  const [findBusy, setFindBusy] = useState(false)
  const [showPostModal, setShowPostModal] = useState(false)

  const [routePhotoFile, setRoutePhotoFile] = useState(null)
  const [routePhotoCaption, setRoutePhotoCaption] = useState('')
  const [routeStory, setRouteStory] = useState('')

  const [myTrips, setMyTrips] = useState([])
  const [myTripsLoading, setMyTripsLoading] = useState(false)
  const [mySocial, setMySocial] = useState({ followers: [], following: [], follower_count: 0, following_count: 0 })

  const [requests, setRequests] = useState([])
  const [friendQuery, setFriendQuery] = useState('')
  const [friendResults, setFriendResults] = useState([])
  const [friendSuggestions, setFriendSuggestions] = useState([])
  const [addingFriendId, setAddingFriendId] = useState(null)
  const [discoverTab, setDiscoverTab] = useState('follow') // 'follow' | 'friends'
  const [profileName, setProfileName] = useState('')
  const [profileTab, setProfileTab] = useState('routes') // 'routes' | 'network' | 'visits'

  // Route Planner State
  const [origin, setOrigin] = useState('')
  const [originCoords, setOriginCoords] = useState(null)
  const [destination, setDestination] = useState('')
  const [stopIds, setStopIds] = useState([])
  const [routeResult, setRouteResult] = useState(null)
  const [plannerMatches, setPlannerMatches] = useState(null)
  const [routeError, setRouteError] = useState('')
  const [routeBusy, setRouteBusy] = useState(false)
  const [geoLoading, setGeoLoading] = useState(false)
  const [tripTitle, setTripTitle] = useState('')
  const [editingTripId, setEditingTripId] = useState(null)
  const [routeLegDrafts, setRouteLegDrafts] = useState([])
  const pendingLegsRef = useRef(null)
  const [tripVisibility, setTripVisibility] = useState('private')
  const [tripStatus, setTripStatus] = useState('planned')
  const [actualTransportCost, setActualTransportCost] = useState('')
  const [notice, setNotice] = useState('')

  // Expense Calculator State
  const [customTransportCost, setCustomTransportCost] = useState('')
  const [parkingTolls, setParkingTolls] = useState(0)
  const [costMode, setCostMode] = useState('pmpml_bus')
  const [autoNightFare, setAutoNightFare] = useState(false)
  const [tripActualDrafts, setTripActualDrafts] = useState({})
  const [plannerTab, setPlannerTab] = useState('matches') // 'matches' | 'nearby' | 'expenses'

  const profileSyncRef = useRef(null)
  const syncedUidRef = useRef(null)

  async function syncFirebaseProfile(firebaseUser, forceTokenRefresh = false) {
    if (profileSyncRef.current) return profileSyncRef.current
    profileSyncRef.current = (async () => {
      const idToken = await firebaseUser.getIdToken(forceTokenRefresh)
      const profile = await api('/api/auth/profile', { token: idToken, method: 'POST', body: { display_name: firebaseUser.displayName || undefined } })
      await api('/api/auth/session', { token: idToken, method: 'POST' })
      syncedUidRef.current = firebaseUser.uid
      setToken(idToken); setUser(profile); setProfileName(profile.display_name)
      setScreen(profile.onboarding_complete ? 'explore' : 'onboarding')
      return profile
    })()
    try { return await profileSyncRef.current }
    finally { profileSyncRef.current = null }
  }

  useEffect(() => {
    if (!auth) { setAuthLoading(false); return }
    let active = true
    const unsubscribe = auth.onIdTokenChanged(async firebaseUser => {
      if (!active) return
      if (!firebaseUser) { syncedUidRef.current = null; setToken(''); setUser(null); setAuthLoading(false); return }
      try {
        if (syncedUidRef.current === firebaseUser.uid) {
          setToken(await firebaseUser.getIdToken())
          return
        }
        await syncFirebaseProfile(firebaseUser, true)
        if (!active) return
      } catch (err) {
        console.error('Profile sync error:', err)
        if (active) { setToken(''); setUser(null) }
      } finally { if (active) setAuthLoading(false) }
    })
    return () => { active = false; unsubscribe() }
  }, [])

  // Load places across screens that need place pickers
  useEffect(() => {
    if (!token || !['explore', 'planner', 'community', 'saved'].includes(screen)) return
    setPlacesLoading(true); setError('')
    const personalized = screen === 'explore' && !category
    const categoryParam = screen === 'explore' && category ? `&category=${encodeURIComponent(category)}` : ''
    api(`/api/places?limit=5000&personalized=${personalized}${categoryParam}`, { token })
      .then(setPlaces).catch(e => setError(errorText(e))).finally(() => setPlacesLoading(false))
  }, [token, screen, user?.id, category])

  useEffect(() => {
    if (!token) return
    api('/api/onboarding/categories', { token }).then(setAvailableCategories).catch(e => setError(errorText(e)))
  }, [token])

  const refreshSaved = useCallback(async () => {
    if (!token) return
    const rows = await api('/api/me/saved', { token }); setSavedPlaces(rows); setSaved(new Set(rows.map(place => place.id)))
  }, [token])

  const refreshMyTrips = useCallback(async () => {
    if (!token) return
    setMyTripsLoading(true)
    try {
      const data = await api('/api/trips/mine', { token })
      setMyTrips(data)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setMyTripsLoading(false)
    }
  }, [token])

  useEffect(() => { if (token) { refreshSaved().catch(() => {}); refreshMyTrips().catch(() => {}) } }, [token, refreshSaved, refreshMyTrips])

  const categories = useMemo(() => availableCategories.map(item => item.category), [availableCategories])
  const tags = useMemo(() => [...new Set(places.flatMap(place => place.tags || []))].sort(), [places])

  const visiblePlaces = useMemo(() => {
    const filtered = places.filter(place =>
      (!query || `${place.name} ${place.name_local || ''} ${place.address || ''}`.toLocaleLowerCase().includes(query.toLocaleLowerCase())) &&
      (!category || place.category === category) &&
      (!tag || place.tags?.includes(tag))
    )
    const seen = new Set()
    return filtered.filter(place => {
      const key = `${place.name.trim().toLocaleLowerCase()}|${Number(place.latitude).toFixed(5)}|${Number(place.longitude).toFixed(5)}`
      if (seen.has(key)) return false
      seen.add(key); return true
    })
  }, [places, query, category, tag])

  const placeById = useMemo(() => new Map(places.map(place => [place.id, place])), [places])

  const routeStops = useMemo(() => {
    const list = []
    if (originCoords) {
      list.push({ id: 'current-location', name: originCoords.name || 'Current Location', latitude: originCoords.latitude, longitude: originCoords.longitude, category: 'location' })
    } else if (origin && placeById.get(origin)) {
      list.push(placeById.get(origin))
    }
    for (const id of stopIds) {
      const p = placeById.get(id)
      if (p) list.push(p)
    }
    if (destination && placeById.get(destination)) {
      list.push(placeById.get(destination))
    }
    return list
  }, [origin, originCoords, destination, stopIds, placeById])

  useEffect(() => {
    if (routeStops.length < 2) {
      setRouteLegDrafts([])
      return
    }
    if (pendingLegsRef.current && pendingLegsRef.current.length === routeStops.length - 1) {
      const preloaded = pendingLegsRef.current
      pendingLegsRef.current = null
      setRouteLegDrafts(routeStops.slice(0, -1).map((from, index) => {
        const to = routeStops[index + 1]
        const src = preloaded[index] || {}
        return {
          from_place_id: from.id,
          to_place_id: to.id,
          from_name: from.name,
          to_name: to.name,
          mode: src.mode || 'bus',
          cost_inr: String(src.cost_inr ?? 20),
          notes: src.notes || src.instruction || `Take ${getModeMeta(src.mode || 'bus').short} from ${from.name} to ${to.name} (₹${src.cost_inr ?? 20} fare)`,
        }
      }))
      return
    }
    setRouteLegDrafts(previous => routeStops.slice(0, -1).map((from, index) => {
      const to = routeStops[index + 1]
      const old = previous.find(leg => String(leg.from_place_id) === String(from.id) && String(leg.to_place_id) === String(to.id))
      if (old) return old
      const segKm = Math.max(0.5, (haversineMeters(Number(from.latitude), Number(from.longitude), Number(to.latitude), Number(to.longitude)) * 1.25) / 1000)
      const defaultFare = segKm <= 5 ? 10 : segKm <= 10 ? 20 : 30
      return {
        from_place_id: from.id,
        to_place_id: to.id,
        from_name: from.name,
        to_name: to.name,
        mode: 'bus',
        cost_inr: String(defaultFare),
        notes: `Take PMPML bus from ${from.name} to ${to.name} (~${segKm.toFixed(1)} km, ₹${defaultFare} fare)`,
      }
    }))
  }, [routeStops])

  // Auto-enrich empty leg drafts with backend suggested transit plan when routeResult arrives
  useEffect(() => {
    const suggestedLegs = routeResult?.transport_estimates?.suggested_plans?.[0]?.legs
    if (!suggestedLegs || !routeStops.length || suggestedLegs.length !== routeStops.length - 1) return
    setRouteLegDrafts(prev => {
      if (!prev.length) return prev
      const needsAutoSeed = prev.every(l => l.cost_inr === '' || l.cost_inr == null)
      if (!needsAutoSeed) return prev
      return prev.map((leg, i) => ({
        ...leg,
        mode: suggestedLegs[i].mode || leg.mode,
        cost_inr: String(suggestedLegs[i].cost_inr ?? 20),
        notes: leg.notes || suggestedLegs[i].notes || suggestedLegs[i].instruction || '',
      }))
    })
  }, [routeResult, routeStops.length])

  const originPlace = useMemo(() => {
    if (originCoords) return { id: 'current-location', name: originCoords.name || 'Current Location', latitude: originCoords.latitude, longitude: originCoords.longitude, category: 'location' }
    if (origin && placeById.get(origin)) return placeById.get(origin)
    return null
  }, [origin, originCoords, placeById])

  const destinationPlace = useMemo(() => {
    if (destination && placeById.get(destination)) return placeById.get(destination)
    return null
  }, [destination, placeById])

  const intermediatePlaces = useMemo(() => stopIds.map(id => placeById.get(id)).filter(Boolean), [stopIds, placeById])

  const activeNearbyPlaces = useMemo(() => {
    if (routeResult?.nearby_places?.length) return routeResult.nearby_places
    const anchor = destinationPlace || originPlace
    if (anchor && Number.isFinite(Number(anchor.latitude)) && Number.isFinite(Number(anchor.longitude))) {
      const aLat = Number(anchor.latitude), aLon = Number(anchor.longitude)
      const excludedIds = new Set([origin, destination, ...stopIds])
      return places
        .filter(p => !excludedIds.has(p.id) && Number.isFinite(Number(p.latitude)) && Number.isFinite(Number(p.longitude)))
        .map(p => ({ ...p, distance_from_route_meters: Math.round(haversineMeters(aLat, aLon, Number(p.latitude), Number(p.longitude))) }))
        .filter(p => p.distance_from_route_meters <= 3500)
        .sort((a, b) => a.distance_from_route_meters - b.distance_from_route_meters)
        .slice(0, 35)
    }
    return places.slice(0, 15).map(p => ({ ...p, distance_from_route_meters: null }))
  }, [routeResult, destinationPlace, originPlace, places, origin, destination, stopIds])

  // Recalculate Route & Matched Posted Routes when Start/End/Stops change in Planner
  useEffect(() => {
    const hasOrigin = Boolean(originCoords || origin)
    if (screen !== 'planner' || !hasOrigin || !destination || origin === destination) {
      setRouteResult(null); setPlannerMatches(null); setRouteError(''); setRouteBusy(false); return
    }
    setRouteResult(null)
    setRouteBusy(true)
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setRouteError('')
      const payload = { destination_id: destination, stop_ids: stopIds }
      if (originCoords) payload.origin_coords = originCoords
      else payload.origin_id = origin

      const findPayload = { destination_id: destination }
      if (originCoords) findPayload.origin_coords = originCoords
      else findPayload.origin_id = origin

      Promise.all([
        api('/api/routes/itinerary', { token, method: 'POST', body: payload, signal: controller.signal }),
        api('/api/routes/find', { token, method: 'POST', body: findPayload, signal: controller.signal }).catch(() => null),
      ])
        .then(([itineraryRes, matchRes]) => {
          setRouteResult(itineraryRes)
          setPlannerMatches(matchRes)
        })
        .catch(e => {
          if (e.name !== 'AbortError') { setRouteResult(null); setRouteError(errorText(e)) }
        })
        .finally(() => { if (!controller.signal.aborted) setRouteBusy(false) })
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [screen, token, origin, originCoords, destination, stopIds])

  // Load Community Routes & People
  const refreshCommunity = useCallback(async () => {
    if (!token) return
    setCommunityLoading(true); setError('')
    try {
      const [routes, people] = await Promise.all([
        api('/api/community/routes', { token }),
        api(`/api/community/people${communityQuery.trim() ? `?q=${encodeURIComponent(communityQuery.trim())}` : ''}`, { token }),
      ])
      setCommunityRoutes(routes)
      setCommunityPeople(people)
    } catch (e) { setError(errorText(e)) }
    finally { setCommunityLoading(false) }
  }, [token, communityQuery])

  useEffect(() => {
    if (!token || !['community', 'add-friends'].includes(screen)) return
    refreshCommunity()
  }, [token, screen, refreshCommunity])

  // Auto-run Start -> End route finder on Routes screen
  useEffect(() => {
    if (!token || screen !== 'community' || !findOriginId || !findDestId || findOriginId === findDestId) {
      if (!findOriginId || !findDestId) setFindResults(null)
      return
    }
    let cancelled = false
    setFindBusy(true)
    api('/api/routes/find', { token, method: 'POST', body: { origin_id: findOriginId, destination_id: findDestId } })
      .then(res => { if (!cancelled) setFindResults(res) })
      .catch(e => { if (!cancelled) setError(errorText(e)) })
      .finally(() => { if (!cancelled) setFindBusy(false) })
    return () => { cancelled = true }
  }, [token, screen, findOriginId, findDestId])

  useEffect(() => {
    if (!token || screen !== 'friends') return
    setBusy(true); setError('')
    Promise.all([api('/api/friends/feed', { token }), api('/api/friends/requests', { token })])
      .then(([trips, incoming]) => { setFeed(trips); setRequests(incoming) }).catch(e => setError(errorText(e))).finally(() => setBusy(false))
  }, [token, screen])

  useEffect(() => {
    if (!token || !['friends', 'add-friends'].includes(screen)) return
    Promise.all([
      api('/api/friends/suggestions', { token }),
      api('/api/friends/requests', { token }),
    ]).then(([sugs, reqs]) => { setFriendSuggestions(sugs); setRequests(reqs) }).catch(e => setError(errorText(e)))
  }, [token, screen])

  useEffect(() => {
    if (!token || screen !== 'saved') return
    refreshSaved().catch(e => setError(errorText(e)))
    refreshMyTrips()
  }, [token, screen, refreshSaved, refreshMyTrips])

  useEffect(() => {
    if (!token || screen !== 'profile') return
    api('/api/me/visits', { token }).then(setVisits).catch(e => setError(errorText(e)))
    api('/api/me/social', { token }).then(setMySocial).catch(e => setError(errorText(e)))
    refreshMyTrips()
  }, [token, screen, refreshMyTrips])

  const followingIdSet = useMemo(() => new Set(communityPeople.filter(p => p.following).map(p => p.id)), [communityPeople])

  async function authenticated(firebaseUser) {
    await syncFirebaseProfile(firebaseUser, true)
  }

  async function logout() {
    await clearSession()
    if (auth) await signOut(auth)
    syncedUidRef.current = null
    setToken(''); setUser(null); setSaved(new Set()); setScreen('explore')
  }

  async function toggleSave(place) {
    try {
      if (saved.has(place.id)) {
        await api(`/api/me/saved/${encodeURIComponent(place.id)}`, { token, method: 'DELETE' })
        setSaved(old => { const next = new Set(old); next.delete(place.id); return next })
        setSavedPlaces(rows => rows.filter(row => row.id !== place.id))
      } else {
        await api(`/api/me/saved/${encodeURIComponent(place.id)}`, { token, method: 'POST' })
        setSaved(old => new Set(old).add(place.id))
        setNotice(`${place.name} saved to your Saved places.`)
      }
    } catch (e) { setError(errorText(e)) }
  }

  async function markVisited(place) {
    try {
      await api(`/api/places/${encodeURIComponent(place.id)}/visits`, { token, method: 'POST', body: { visit_date: new Date().toISOString().slice(0, 10) } })
      setNotice(`${place.name} added to your visits on Profile.`)
      api('/api/me/visits', { token }).then(setVisits).catch(() => {})
    } catch (e) { setError(errorText(e)) }
  }

  function startNewTrip(shareRoute = false) {
    setEditingTripId(null)
    pendingLegsRef.current = null
    setOrigin('')
    setOriginCoords(null)
    setDestination('')
    setStopIds([])
    setRouteResult(null)
    setPlannerMatches(null)
    setTripTitle('')
    setTripVisibility(shareRoute ? 'public' : 'private')
    setTripStatus('planned')
    setActualTransportCost('')
    setParkingTolls(0)
    setRoutePhotoFile(null)
    setRoutePhotoCaption('')
    setRouteStory('')
    setRouteError('')
    setScreen('planner')
  }

  function planTo(place) {
    setEditingTripId(null)
    setDestination(place.id)
    setTripTitle(`Trip to ${place.name}`)
    setRouteError('')
    setScreen('planner')
  }

  function addStop(place) {
    if (place.id !== origin && place.id !== destination && !stopIds.includes(place.id)) {
      setStopIds(old => [...old, place.id])
      setNotice(`Added "${place.name}" to your Route Planner stops.`)
    }
  }

  function handleUseGeolocation() {
    if (!navigator.geolocation) {
      setRouteError('Geolocation is not supported by your browser.')
      return
    }
    setGeoLoading(true); setRouteError('')
    navigator.geolocation.getCurrentPosition(
      async position => {
        const lat = position.coords.latitude, lon = position.coords.longitude
        try {
          const nearest = await api(`/api/places/nearest?lat=${lat}&lon=${lon}`, { token })
          setOriginCoords({ latitude: lat, longitude: lon, name: `Current Location (near ${nearest.name})` })
        } catch {
          setOriginCoords({ latitude: lat, longitude: lon, name: 'Current Location' })
        }
        setOrigin('current-location'); setGeoLoading(false)
      },
      error => {
        setGeoLoading(false)
        if (error.code === 1) setRouteError('Location permission denied. Search for a starting place or pick a Pune hub below.')
        else if (error.code === 2) setRouteError('Current location unavailable. Choose a starting place below.')
        else setRouteError('Could not get GPS fix. Search for your starting place or pick a hub.')
      },
      { enableHighAccuracy: false, timeout: 25000, maximumAge: 300000 }
    )
  }

  function pickQuickStart(hub, target = 'origin') {
    const match = resolveHubPlace(hub, places)
    if (match) {
      if (target === 'origin') { setOrigin(match.id); setOriginCoords(null) }
      else setDestination(match.id)
      setRouteError('')
    }
  }

  function swapOriginAndDestination() {
    if (originCoords) {
      setRouteError('Cannot swap a GPS coordinate location with a destination. Select a named start place to swap.')
      return
    }
    if (!origin || !destination) return
    const oldOrigin = origin, oldDest = destination
    setOrigin(oldDest); setDestination(oldOrigin); setRouteError('')
  }

  function moveStop(index, direction) {
    const target = index + direction
    if (target < 0 || target >= stopIds.length) return
    const next = [...stopIds]
    const temp = next[index]
    next[index] = next[target]
    next[target] = temp
    setStopIds(next)
  }

  function removeStop(id) {
    setStopIds(old => old.filter(x => x !== id))
  }

  // Cost & Expense calculations (zero nulls once routeResult exists)
  const distanceKm = useMemo(() => routeResult?.route?.distance_meters ? (routeResult.route.distance_meters / 1000) : 0, [routeResult])
  const busEstimate = routeResult?.transport_estimates?.pmpml_bus
  const autoEstimate = routeResult?.transport_estimates?.metered_auto
  const taxiEstimate = routeResult?.transport_estimates?.metered_taxi
  const suggestedPlans = routeResult?.transport_estimates?.suggested_plans || []

  const selectedTravelCost = useMemo(() => {
    if (!routeResult) return 0
    if (costMode === 'pmpml_bus') return Number(busEstimate?.fare_inr ?? busEstimate?.fallback_fare_inr ?? 20)
    if (costMode === 'metered_auto') return Number((autoNightFare ? autoEstimate?.night_fare_inr : autoEstimate?.day_fare_inr) ?? 30)
    if (costMode === 'metered_taxi') return Number(taxiEstimate?.fare_inr ?? 37)
    if (customTransportCost.trim()) return Number(customTransportCost)
    return routeLegDrafts.reduce((sum, leg) => sum + (Number(leg.cost_inr) || 0), 0)
  }, [routeResult, costMode, busEstimate, autoEstimate, taxiEstimate, autoNightFare, customTransportCost, routeLegDrafts])

  const legSum = useMemo(() => routeLegDrafts.reduce((sum, leg) => sum + (Number(leg.cost_inr) || 0), 0), [routeLegDrafts])

  const totalExpense = useMemo(() => {
    if (!routeResult) return 0
    const baseTransport = routeLegDrafts.length > 0 ? legSum : selectedTravelCost
    return Math.round(baseTransport + Number(parkingTolls || 0))
  }, [routeResult, routeLegDrafts.length, legSum, selectedTravelCost, parkingTolls])

  function applySuggestedPlan(plan, customOrigin = null, customDest = null) {
    if (!plan) return
    if (customOrigin && customOrigin.id && customOrigin.id !== 'current-location') setOrigin(customOrigin.id)
    if (customDest && customDest.id) setDestination(customDest.id)
    if (plan.legs && plan.legs.length) {
      pendingLegsRef.current = plan.legs
      setRouteLegDrafts(plan.legs.map(l => ({
        from_place_id: l.from_place_id || origin,
        to_place_id: l.to_place_id || destination,
        from_name: l.from_name,
        to_name: l.to_name,
        mode: l.mode || 'bus',
        cost_inr: String(l.cost_inr ?? 20),
        notes: l.notes || l.instruction || '',
      })))
    }
    setCostMode(plan.transport_mode || 'pmpml_bus')
    setScreen('planner')
    setNotice(`Applied "${plan.title}" (${plan.legs?.length || 1} step(s), ₹${plan.total_cost_inr}) into Route Planner. Customize any step or save it!`)
  }

  function applyModeFaresToSteps(modeKey) {
    setCostMode(modeKey)
    const matchingPlan = suggestedPlans.find(p => p.transport_mode === modeKey)
    if (matchingPlan && matchingPlan.legs?.length === routeLegDrafts.length) {
      setRouteLegDrafts(matchingPlan.legs.map((l, idx) => ({
        ...routeLegDrafts[idx],
        mode: l.mode,
        cost_inr: String(l.cost_inr),
        notes: l.notes || l.instruction || '',
      })))
      setNotice(`Updated travel steps to ${matchingPlan.title} fares (₹${matchingPlan.total_cost_inr}).`)
    }
  }

  async function createTrip() {
    if (!routeResult || routeStops.length < 2) return
    if (originCoords || !origin || !destination || routeStops[0]?.id !== origin || routeStops.at(-1)?.id !== destination || routeResult.route?.geometry?.coordinates?.length < 2) {
      setError('Choose a real catalog start and destination, then wait for the road route to finish before saving.')
      return
    }
    if (routePhotoFile && tripVisibility === 'private') {
      setError('Choose Followers, Friends, or Everyone to share this route photo.')
      return
    }
    if (tripStatus === 'wishlisted' && tripVisibility !== 'private') {
      setError('Wishlist routes must remain Private until planned or completed.')
      return
    }
    const placeIdsToSave = routeStops.filter(p => p.id !== 'current-location').map(p => p.id)
    if (routeLegDrafts.length !== placeIdsToSave.length - 1 || routeLegDrafts.some(leg => leg.cost_inr === '' || !Number.isFinite(Number(leg.cost_inr)))) {
      setError('Add a transport mode and fare for every step between your selected places.')
      return
    }
    const legs = routeLegDrafts.map(leg => ({
      ...leg,
      cost_inr: Number(leg.cost_inr),
      notes: leg.notes?.trim() || `Take ${getModeMeta(leg.mode).short} from ${leg.from_name} to ${leg.to_name} (₹${Number(leg.cost_inr)} fare)`,
    }))
    const legCost = legs.reduce((sum, leg) => sum + leg.cost_inr, 0)
    const uniqueModes = new Set(legs.map(l => l.mode))
    const resolvedTransportMode = uniqueModes.size > 1 ? 'multi_modal' : costMode

    try {
      const trip = await api(editingTripId ? `/api/trips/${editingTripId}` : '/api/trips', {
        token,
        method: editingTripId ? 'PATCH' : 'POST',
        body: {
          title: tripTitle.trim() || `${routeStops[0].name} to ${routeStops.at(-1).name}`,
          description: routeStory.trim() || `Pune route (${distanceKm.toFixed(1)} km, ₹${legCost + Number(parkingTolls || 0)}).`,
          visibility: tripVisibility,
          status: tripStatus,
          place_ids: placeIdsToSave,
          transport_mode: resolvedTransportMode,
          estimated_transport_cost_inr: legCost,
          actual_transport_cost_inr: tripStatus === 'completed' ? (actualTransportCost !== '' ? Number(actualTransportCost) : legCost) : null,
          other_costs_inr: Number(parkingTolls || 0),
          fare_estimate_source: costMode === 'pmpml_bus' ? busEstimate?.source || 'PMPML stage estimate' : costMode === 'metered_auto' ? autoEstimate?.source || 'Pune RTA auto meter' : costMode === 'metered_taxi' ? taxiEstimate?.source || 'Pune RTA taxi meter' : 'User-entered multi-leg fares',
          legs,
        },
      })
      let photoMessage = ''
      if (routePhotoFile) {
        try {
          await uploadTripPhoto(`/api/trips/${trip.id}/photos`, routePhotoFile, routePhotoCaption, token)
        } catch (photoError) {
          photoMessage = ` Route saved, but photo upload failed: ${errorText(photoError)}`
        }
      }
      setNotice(`${trip.status[0].toUpperCase()}${trip.status.slice(1)} route ${editingTripId ? 'updated' : 'saved'} (${legs.length} steps · ₹${legCost} transit).${photoMessage}`)
      setEditingTripId(null)
      setTripTitle('')
      setActualTransportCost('')
      setRoutePhotoFile(null); setRoutePhotoCaption('')
      refreshMyTrips()
      if (trip.visibility !== 'private') api('/api/community/routes', { token }).then(setCommunityRoutes).catch(() => {})
    } catch (e) { setError(errorText(e)) }
  }

  async function updateMyTrip(tripId, changes) {
    try {
      const updated = await api(`/api/trips/${tripId}`, { token, method: 'PATCH', body: changes })
      setMyTrips(rows => rows.map(row => row.id === tripId ? { ...row, ...updated } : row))
      if (updated.visibility !== 'private') refreshCommunity().catch(() => {})
      setNotice('Trip updated.')
    } catch (e) { setError(errorText(e)) }
  }

  async function deleteMyTrip(tripId) {
    if (!confirm('Are you sure you want to delete this trip?')) return
    try {
      await api(`/api/trips/${tripId}`, { token, method: 'DELETE' })
      setMyTrips(rows => rows.filter(r => r.id !== tripId))
      setCommunityRoutes(rows => rows.filter(r => r.id !== tripId))
      setNotice('Trip deleted.')
    } catch (e) { setError(errorText(e)) }
  }

  function loadTripIntoPlanner(trip, editMode = false) {
    const normalized = normalizeTripForUI(trip)
    const stops = normalized.stops || []
    if (stops.length < 2) return
    pendingLegsRef.current = normalized.legs
    setOrigin(String(stops[0].id))
    setOriginCoords(null)
    setDestination(String(stops[stops.length - 1].id))
    setStopIds(stops.slice(1, -1).map(s => String(s.id)))
    setTripTitle(editMode ? normalized.title : `${normalized.title} (Custom)`)
    setRouteStory(normalized.description || '')
    setTripStatus(editMode ? (normalized.status || 'planned') : 'planned')
    setTripVisibility(editMode ? (normalized.visibility || 'private') : 'private')
    setParkingTolls(Number(normalized.other_costs_inr || 0))
    setActualTransportCost(normalized.actual_transport_cost_inr != null ? String(normalized.actual_transport_cost_inr) : '')
    setCostMode(normalized.transport_mode && normalized.transport_mode !== 'multi_modal' ? normalized.transport_mode : 'pmpml_bus')
    setEditingTripId(editMode ? normalized.id : null)
    setRouteLegDrafts(normalized.legs.map(leg => ({
      from_place_id: String(leg.from_place_id || ''),
      to_place_id: String(leg.to_place_id || ''),
      from_name: leg.from_name,
      to_name: leg.to_name,
      mode: leg.mode || 'bus',
      cost_inr: String(leg.cost_inr ?? 20),
      notes: leg.notes || leg.instruction || '',
    })))
    setScreen('planner')
    setNotice(editMode ? `Editing "${normalized.title}". Update stops, fares, or visibility below.` : `Loaded "${normalized.title}" into Route Planner. Customize stops or fares and save/post your version!`)
  }

  function editTripInPlanner(trip) {
    loadTripIntoPlanner(trip, true)
  }

  async function searchPeople(event) {
    event?.preventDefault(); setError('')
    if (friendQuery.trim().length < 2) { setFriendResults([]); return }
    try { setFriendResults(await api(`/api/friends/search?q=${encodeURIComponent(friendQuery.trim())}`, { token })) } catch (e) { setError(errorText(e)) }
  }

  async function sendRequest(id) {
    try {
      await api('/api/friends/requests', { token, method: 'POST', body: { user_id: id } })
      setFriendResults(rows => rows.map(row => row.id === id ? { ...row, friendship_status: 'pending', request_sent_by_me: true } : row))
      setNotice('Friend request sent.')
    } catch (e) { setError(errorText(e)) }
  }

  async function respondRequest(id, status) {
    try {
      await api(`/api/friends/requests/${id}/respond`, { token, method: 'POST', body: { status } })
      setRequests(rows => rows.filter(row => row.friendship_id !== id))
      setNotice(status === 'accepted' ? 'You are now friends.' : 'Request declined.')
    } catch (e) { setError(errorText(e)) }
  }

  async function addDemoFriend(person) {
    setAddingFriendId(person.id); setError('')
    try {
      await api(`/api/friends/suggestions/${person.id}`, { token, method: 'POST' })
      setFriendSuggestions(rows => rows.filter(row => row.id !== person.id))
      const trips = await api('/api/friends/feed', { token })
      setFeed(trips); setScreen('friends')
      setNotice(`${person.display_name} added to your Friends feed.`)
    } catch (e) { setError(errorText(e)) }
    finally { setAddingFriendId(null) }
  }

  async function toggleLike(trip) {
    try {
      await api(`/api/trips/${trip.id}/likes`, { token, method: trip.liked_by_me ? 'DELETE' : 'POST' })
      setFeed(rows => rows.map(row => row.id === trip.id ? { ...row, liked_by_me: !row.liked_by_me, like_count: Math.max(0, (row.like_count || 0) + (row.liked_by_me ? -1 : 1)) } : row))
      setMyTrips(rows => rows.map(row => row.id === trip.id ? { ...row, liked_by_me: !row.liked_by_me, like_count: Math.max(0, (row.like_count || 0) + (row.liked_by_me ? -1 : 1)) } : row))
    } catch (e) { setError(errorText(e)) }
  }

  async function toggleRouteReaction(trip, reaction) {
    try {
      await api(`/api/trips/${trip.id}/reactions`, { token, method: trip.my_reaction === reaction ? 'DELETE' : 'PUT', body: trip.my_reaction === reaction ? undefined : { reaction } })
      await refreshCommunity()
      if (findOriginId && findDestId && findOriginId !== findDestId) {
        api('/api/routes/find', { token, method: 'POST', body: { origin_id: findOriginId, destination_id: findDestId } }).then(setFindResults).catch(() => {})
      }
    } catch (e) { setError(errorText(e)) }
  }

  async function toggleFollowById(personId, currentlyFollowing) {
    try {
      await api(`/api/community/people/${personId}/follow`, { token, method: currentlyFollowing ? 'DELETE' : 'POST' })
      await refreshCommunity()
      if (screen === 'profile') api('/api/me/social', { token }).then(setMySocial).catch(() => {})
      setNotice(currentlyFollowing ? 'Unfollowed traveler.' : 'Following traveler! Their routes will appear in your Routes feed.')
    } catch (e) { setError(errorText(e)) }
  }

  async function searchCommunityPeople(event) {
    event?.preventDefault()
    try { setCommunityPeople(await api(`/api/community/people?q=${encodeURIComponent(communityQuery.trim())}`, { token })) }
    catch (e) { setError(errorText(e)) }
  }

  async function saveRoute(trip) {
    try {
      await api(`/api/trips/${trip.id}/save`, { token, method: 'POST' })
      await refreshMyTrips()
      setNotice(`Saved a customizable copy of "${trip.title}" to your Saved trips!`)
    } catch (e) { setError(errorText(e)) }
  }

  async function updateProfileHandler(event) {
    event.preventDefault()
    try {
      const updated = await api('/api/me', { token, method: 'PATCH', body: { display_name: profileName, profile_image_url: user.profile_image_url || null } })
      setUser(updated); setNotice('Profile updated.')
    } catch (e) { setError(errorText(e)) }
  }

  if (authLoading) return <div className="full-loading"><span className="spinner"/> Opening your travel notebook…</div>
  if (!token || !user) return <AuthScreen onAuthenticated={authenticated}/>
  if (screen === 'onboarding') return <Onboarding token={token} existing={Boolean(user.onboarding_complete)} onCancel={() => setScreen(returnScreen)} onDone={updated => { setUser(updated); setScreen(returnScreen === 'profile' && user.onboarding_complete ? 'profile' : 'explore') }}/>

  const nav = [
    ['explore', 'Explore', Compass],
    ['community', 'Routes', UsersRound],
    ['planner', 'Route Planner', MapIcon],
    ['saved', 'Saved', Bookmark],
    ['profile', 'Profile', UserRound],
    ['add-friends', 'Discover', UserPlus],
  ]

  const filteredSavedTrips = myTrips.filter(t => savedTripFilter === 'all' || t.status === savedTripFilter)

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#" onClick={e => { e.preventDefault(); setScreen('explore') }}>
          <span className="brand-glyph">f</span> traveling<span>Fox</span>
        </a>
        <nav className="main-nav">
          {nav.map(([key, label, Icon]) => (
            <button key={key} className={screen === key ? 'active' : ''} onClick={() => { setError(''); setScreen(key) }}>
              <Icon size={16} />{label}
            </button>
          ))}
        </nav>
        <div className="top-right">
          <span className="city-pill"><i />Pune, India</span>
          <button className="user-menu" onClick={() => setScreen('profile')}>
            <span className="user-avatar">{(user.display_name || 'T').slice(0, 1).toUpperCase()}</span>
            <span className="user-name">{user.display_name}</span>
          </button>
          <button className="logout-button" onClick={logout} title="Sign out"><LogOut size={16} /></button>
        </div>
      </header>

      <section className="hero-strip">
        <div>
          <span className="eyebrow"><i /> PUNE TRANSIT & TRAVEL HUB</span>
          <h1>
            {screen === 'explore' ? <>Find your <em>Pune moment.</em></>
              : screen === 'community' ? <>Routes from <em>real travelers.</em></>
              : screen === 'planner' ? <>Plan, match & <em>navigate Pune.</em></>
              : screen === 'saved' ? <>Your saved <em>places & trips.</em></>
              : screen === 'add-friends' ? <>Discover travelers <em>to follow.</em></>
              : screen === 'friends' ? <>Routes shared <em>with friends.</em></>
              : <>Your travel <em>notebook.</em></>}
          </h1>
          <p>
            {screen === 'explore' ? 'Browse 2,300+ Pune places tailored to your interests. Save or start a trip from any spot.'
              : screen === 'community' ? 'Enter a start & destination to find the best-fit posted routes with bus, metro & auto fares — or post your own.'
              : screen === 'planner' ? 'Pick a start and destination to see matching community routes, step-by-step transit navigation, road map, and exact fares.'
              : screen === 'saved' ? 'Manage your saved trips (Planned, Completed, Wishlist) and bookmarked Pune places.'
              : screen === 'add-friends' ? 'Follow Pune explorers to see their shared routes and transport tips in your feed.'
              : screen === 'friends' ? 'Routes shared specifically with your accepted friends.'
              : 'Edit your profile, customize your routes, and check your followers, following, and visited places.'}
          </p>
        </div>
        <div className="hero-actions-right">
          <button type="button" className="primary-button" onClick={() => setShowPostModal(true)}>
            <Send size={14} /> Post a Route
          </button>
        </div>
      </section>

      <div className="secondary-nav">
        <button className={screen === 'explore' ? 'selected' : ''} onClick={() => setScreen('explore')}><Compass size={15} /> Explore places</button>
        <button className={screen === 'community' ? 'selected' : ''} onClick={() => setScreen('community')}><Navigation size={15} /> Find posted routes</button>
        <button className={screen === 'planner' ? 'selected' : ''} onClick={() => setScreen('planner')}><Route size={15} /> Route Planner</button>
        <button className={screen === 'saved' ? 'selected' : ''} onClick={() => setScreen('saved')}><Bookmark size={15} /> Saved ({myTrips.length} trips · {savedPlaces.length} places)</button>
        <button className={screen === 'friends' ? 'selected' : ''} onClick={() => setScreen('friends')}><UsersRound size={15} /> Friends feed</button>
        <span className="secondary-rule" />
        <span className="secondary-copy">{user.onboarding_complete ? 'Personalized to your interests' : 'Set preferences for personalized picks'}</span>
      </div>

      {error && <div className="global-error"><CircleAlert size={16} /><span>{error}</span><button onClick={() => setError('')} aria-label="Dismiss"><X size={15} /></button></div>}
      {notice && <div className="global-notice"><Check size={15} /><span>{notice}</span>{screen !== 'planner' && stopIds.length > 0 && <button className="text-button" onClick={() => setScreen('planner')}>Open Planner →</button>}<button onClick={() => setNotice('')} aria-label="Dismiss"><X size={15} /></button></div>}

      {/* ── 1. EXPLORE SCREEN ── */}
      {screen === 'explore' && (
        <section className="content-area">
          <div className="content-heading">
            <div>
              <span className="section-label">A GOOD PLACE TO START</span>
              <h2>Explore Pune</h2>
              <p>{placesLoading ? 'Finding places…' : `${visiblePlaces.length} places to explore`}</p>
            </div>
            <div className="feed-controls">
              <label className="search-input"><Search size={16} /><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search place or area..." /></label>
              <label className="filter-select"><SlidersHorizontal size={15} /><select value={category} onChange={e => setCategory(e.target.value)}><option value="">All categories</option>{categories.map(item => <option key={item} value={item}>{categoryLabels(item)}</option>)}</select></label>
              <label className="filter-select tag-select"><select value={tag} onChange={e => setTag(e.target.value)}><option value="">All tags</option>{tags.map(item => <option key={item}>{item}</option>)}</select></label>
              <button className="primary-button new-trip-btn" onClick={() => startNewTrip(false)}><Route size={15} />Start new trip</button>
            </div>
          </div>

          {placesLoading ? (
            <div className="loading-panel"><span className="spinner" /> Loading places from your Pune guide…</div>
          ) : visiblePlaces.length ? (
            <div className="place-grid">
              {visiblePlaces.slice(0, 120).map(place => (
                <PlaceCard
                  key={place.id}
                  place={place}
                  saved={saved.has(place.id)}
                  onSave={() => toggleSave(place)}
                  onPlanTo={() => planTo(place)}
                  onPlan={() => addStop(place)}
                  onVisit={() => markVisited(place)}
                />
              ))}
            </div>
          ) : (
            <div className="empty-panel">
              <span className="empty-icon"><Compass /></span>
              <h3>{error ? 'Your place guide is unavailable' : 'No places match yet'}</h3>
              <p>{error || 'Try a different search or category.'}</p>
              {!error && <button className="text-button" onClick={() => { setQuery(''); setCategory(''); setTag('') }}>Clear filters</button>}
            </div>
          )}
        </section>
      )}

      {/* ── 2. ROUTES SCREEN (COMMUNITY + START->END ROUTE FINDER + POST) ── */}
      {screen === 'community' && (
        <section className="content-area social-area community-area">
          <div className="content-heading">
            <div>
              <span className="section-label">START → END ROUTE FINDER & COMMUNITY HUB</span>
              <h2>Find & Share Pune Routes</h2>
              <p>Search by Start & End location to find matching posted routes with step-by-step bus, metro & auto fares — or post your own route.</p>
            </div>
            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <button className="outline-button" onClick={() => startNewTrip(true)}><MapIcon size={15} /> Open Map Planner</button>
              <button className="primary-button" onClick={() => setShowPostModal(true)}><Send size={15} /> Post a Route</button>
            </div>
          </div>

          {/* Start -> End Route Finder Panel */}
          <section className="route-finder-panel">
            <div className="route-finder-header">
              <div>
                <span className="section-label">SMART ROUTE MATCHER</span>
                <h3>Where are you going? Find posted routes & step-by-step transit</h3>
              </div>
              {(findOriginId || findDestId) && (
                <button type="button" className="text-button" onClick={() => { setFindOriginId(''); setFindDestId(''); setFindResults(null) }}>
                  Clear search
                </button>
              )}
            </div>
            <div className="route-finder-inputs">
              <PlaceSearchSelect
                label="FROM (START LOCATION)"
                value={findOriginId}
                places={places}
                onChange={setFindOriginId}
                onClear={() => setFindOriginId('')}
                placeholder="e.g. Upper Indira Nagar (Shani Maruti), Swargate..."
              />
              <button
                type="button"
                className="finder-swap-btn"
                onClick={() => { if (findOriginId && findDestId) { const o = findOriginId; setFindOriginId(findDestId); setFindDestId(o) } }}
                disabled={!findOriginId || !findDestId}
                title="Swap start and end"
              >
                <ArrowUpDown size={15} />
              </button>
              <PlaceSearchSelect
                label="TO (DESTINATION)"
                value={findDestId}
                places={places.filter(p => p.id !== findOriginId)}
                onChange={setFindDestId}
                onClear={() => setFindDestId('')}
                placeholder="e.g. Shivajinagar (Sawai Gandharva), Shaniwar Wada..."
              />
            </div>

            <div className="finder-quick-examples">
              <span>Quick try:</span>
              <button
                type="button"
                className="start-chip"
                onClick={() => {
                  const s = resolveHubPlace(PUNE_HUBS[0], places)
                  const d = resolveHubPlace(PUNE_HUBS[2], places)
                  if (s && d) { setFindOriginId(s.id); setFindDestId(d.id) }
                }}
              >
                🚌 Upper Indira Nagar → Shivajinagar
              </button>
              <button
                type="button"
                className="start-chip"
                onClick={() => {
                  const s = resolveHubPlace(PUNE_HUBS[1], places)
                  const d = resolveHubPlace(PUNE_HUBS[4], places)
                  if (s && d) { setFindOriginId(s.id); setFindDestId(d.id) }
                }}
              >
                🚇 Swargate → Shaniwar Wada
              </button>
              <button
                type="button"
                className="start-chip"
                onClick={() => {
                  const s = resolveHubPlace(PUNE_HUBS[3], places)
                  const d = resolveHubPlace(PUNE_HUBS[6], places)
                  if (s && d) { setFindOriginId(s.id); setFindDestId(d.id) }
                }}
              >
                🚆 Pune Station → Viman Nagar
              </button>
              <button
                type="button"
                className="start-chip"
                onClick={() => {
                  const s = resolveHubPlace(PUNE_HUBS[5], places)
                  const d = resolveHubPlace(PUNE_HUBS[1], places)
                  if (s && d) { setFindOriginId(s.id); setFindDestId(d.id) }
                }}
              >
                🌳 Kothrud → Swargate
              </button>
            </div>

            {findBusy && <div className="route-progress"><span className="spinner" /> Matching posted routes and computing Pune transit steps…</div>}

            {findResults && (
              <div className="finder-results-block">
                <div className="finder-section-title">
                  <b>
                    {findResults.matched_routes.length > 0
                      ? `✅ ${findResults.matched_routes.length} Best-Fit Posted Route(s) Found`
                      : 'No exact community post yet — use our verified Pune transit navigation below or post this route!'}
                  </b>
                  <small>
                    {findResults.origin.name} → {findResults.destination.name} · Direct road {(findResults.direct_route.distance_meters / 1000).toFixed(1)} km (~{Math.round(findResults.direct_route.duration_seconds / 60)} min)
                  </small>
                </div>

                {findResults.matched_routes.length > 0 && (
                  <div className="trip-feed community-route-feed">
                    {findResults.matched_routes.map(trip => (
                      <TripCard
                        key={`match-${trip.id}`}
                        trip={trip}
                        token={token}
                        currentUserId={user.id}
                        isFollowingAuthor={followingIdSet.has(trip.owner_id)}
                        onFollow={() => toggleFollowById(trip.owner_id, followingIdSet.has(trip.owner_id))}
                        onReact={reaction => toggleRouteReaction(trip, reaction)}
                        onSave={() => saveRoute(trip)}
                        onOpen={() => loadTripIntoPlanner(trip, false)}
                      />
                    ))}
                  </div>
                )}

                {findResults.suggested_plans?.length > 0 && (
                  <div className="suggested-transit-block">
                    <span className="section-label">RECOMMENDED TRANSIT NAVIGATION FOR THIS TRIP</span>
                    <div className="suggested-plans-grid">
                      {findResults.suggested_plans.map(plan => (
                        <div className="suggested-plan-card" key={plan.id}>
                          <div className="suggested-plan-top">
                            <b>{plan.title}</b>
                            <span className="fit-pill">{plan.badge}</span>
                          </div>
                          <div className="suggested-plan-stats">
                            <span><b>₹{plan.total_cost_inr}</b> total</span>
                            <span>·</span>
                            <span>{plan.distance_km} km</span>
                            <span>·</span>
                            <span>~{plan.duration_minutes} min</span>
                          </div>
                          <div className="suggested-plan-steps">
                            {(plan.display_steps || plan.legs.map(l => l.instruction)).map((stepText, idx) => (
                              <div key={idx} className="suggested-step-line">
                                <span className="leg-step-num">{idx + 1}</span>
                                <span>{stepText}</span>
                              </div>
                            ))}
                          </div>
                          <button
                            type="button"
                            className="primary-button"
                            onClick={() => applySuggestedPlan(plan, findResults.origin, findResults.destination)}
                          >
                            <MapIcon size={13} /> Use & Customize Plan
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>

          {/* All Community Routes Feed */}
          <div className="content-heading" style={{ marginTop: '22px' }}>
            <div>
              <span className="section-label">ALL SHARED ITINERARIES</span>
              <h3>Community Routes ({communityRoutes.length})</h3>
            </div>
          </div>

          {communityLoading ? (
            <div className="loading-panel"><span className="spinner" />Loading community routes…</div>
          ) : communityRoutes.length ? (
            <div className="trip-feed community-route-feed">
              {communityRoutes.map(trip => (
                <TripCard
                  key={trip.id}
                  trip={trip}
                  token={token}
                  currentUserId={user.id}
                  isFollowingAuthor={followingIdSet.has(trip.owner_id)}
                  onFollow={() => toggleFollowById(trip.owner_id, followingIdSet.has(trip.owner_id))}
                  onReact={reaction => toggleRouteReaction(trip, reaction)}
                  onSave={() => saveRoute(trip)}
                  onOpen={() => loadTripIntoPlanner(trip, false)}
                  onEdit={trip.owner_id === user.id ? () => editTripInPlanner(trip) : undefined}
                  onDelete={trip.owner_id === user.id ? () => deleteMyTrip(trip.id) : undefined}
                />
              ))}
            </div>
          ) : (
            <div className="empty-panel">
              <span className="empty-icon"><Route /></span>
              <h3>No shared routes yet</h3>
              <p>Post the first Pune route with step-by-step fares and transport tips.</p>
              <button className="primary-button" onClick={() => setShowPostModal(true)}>Post a Route<ArrowRight size={15} /></button>
            </div>
          )}
        </section>
      )}

      {/* ── 3. ROUTE PLANNER SCREEN ── */}
      {screen === 'planner' && (
        <section className="planner-layout">
          <aside className="planner-sidebar">
            <div className="panel-header">
              <div><span className="section-label">YOUR JOURNEY</span><h2>{editingTripId ? 'Modify Route' : 'Plan a Route'}</h2></div>
              <button className="text-button" onClick={() => startNewTrip(false)}>Reset</button>
            </div>

            {editingTripId && (
              <div className="planner-edit-banner">
                <span className="edit-badge"><Edit3 size={12} /> Editing existing route</span>
                <button type="button" className="text-button" onClick={() => setEditingTripId(null)}>Save as new</button>
              </div>
            )}

            <PlaceSearchSelect
              label="STARTING POINT"
              value={origin}
              coords={originCoords}
              places={places}
              onChange={id => { setOrigin(id); setOriginCoords(null); setRouteError('') }}
              onClear={() => { setOrigin(''); setOriginCoords(null); setRouteError('') }}
              onUseGeolocation={handleUseGeolocation}
              geoLoading={geoLoading}
              placeholder="Search start place or area..."
            />

            {!origin && !originCoords && (
              <div className="start-prompt-box">
                <div className="start-prompt-header">
                  <Navigation size={13} color="#1e8e3e" />
                  <span>Quick Pune starting points:</span>
                </div>
                <div className="start-hub-chips">
                  <button type="button" className="start-chip gps-chip" onClick={handleUseGeolocation} disabled={geoLoading}>
                    <Crosshair size={12} /> {geoLoading ? 'Detecting…' : 'Current GPS'}
                  </button>
                  {PUNE_HUBS.slice(0, 6).map(hub => (
                    <button key={hub.id} type="button" className="start-chip" onClick={() => pickQuickStart(hub, 'origin')}>{hub.label}</button>
                  ))}
                </div>
              </div>
            )}

            <div className="planner-swap-row">
              <button type="button" className="swap-stops-btn" onClick={swapOriginAndDestination} disabled={!origin || !destination}>
                <ArrowUpDown size={12} /> Swap Start & Destination
              </button>
            </div>

            {stopIds.length > 0 && (
              <div className="planner-stop-list">
                <label className="field-label" style={{ margin: '4px 0 2px' }}>INTERMEDIATE STOPS ({stopIds.length})</label>
                {stopIds.map((id, index) => {
                  const p = placeById.get(id)
                  return (
                    <div className="planner-stop" key={id}>
                      <span className="stop-num">{index + 1}</span>
                      <div className="stop-info"><b>{p?.name || 'Place'}</b><small>{categoryLabels(p?.category)}</small></div>
                      <div className="stop-actions">
                        <button type="button" className="stop-reorder-btn" disabled={index === 0} onClick={() => moveStop(index, -1)}><ArrowUp size={13} /></button>
                        <button type="button" className="stop-reorder-btn" disabled={index === stopIds.length - 1} onClick={() => moveStop(index, 1)}><ArrowDown size={13} /></button>
                        <button type="button" className="stop-remove-btn" onClick={() => removeStop(id)}><X size={14} /></button>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}

            <PlaceSearchSelect
              label="DESTINATION"
              value={destination}
              places={places.filter(p => p.id !== origin)}
              onChange={id => { setDestination(id); setRouteError('') }}
              onClear={() => { setDestination(''); setRouteError('') }}
              placeholder="Search destination place..."
            />

            {!destination && (
              <div className="start-prompt-box" style={{ marginTop: '4px' }}>
                <div className="start-prompt-header"><MapPin size={13} color="#d93025" /><span>Quick destinations:</span></div>
                <div className="start-hub-chips">
                  {PUNE_HUBS.slice(1, 7).map(hub => (
                    <button key={`dest-${hub.id}`} type="button" className="start-chip" onClick={() => pickQuickStart(hub, 'dest')}>{hub.label}</button>
                  ))}
                </div>
              </div>
            )}

            {routeBusy && <div className="route-progress"><span className="spinner" /> Calculating road route & matching posted routes…</div>}
            {routeError && <div className="route-error"><CircleAlert size={15} />{routeError}</div>}

            {routeResult && (
              <div className="route-metrics">
                <span><Route size={16} /><b>{distanceKm.toFixed(1)} km</b></span>
                <span><Clock3 size={15} />{Math.round(routeResult.route.duration_seconds / 60)} min</span>
                <span><IndianRupee size={15} /><b>₹{totalExpense}</b> total</span>
                <small>OSRM road route · Zero-null estimate</small>
              </div>
            )}

            {routeResult && (
              <div className="save-trip-form" style={{ marginTop: '12px' }}>
                <section className="route-leg-editor">
                  <div>
                    <b>Step-by-step travel legs ({routeLegDrafts.length})</b>
                    <small>Choose mode, fare, and instructions per leg. Total is auto-summed.</small>
                  </div>
                  {routeLegDrafts.map((leg, index) => (
                    <div className="route-leg-row" key={`${leg.from_place_id}-${leg.to_place_id}`}>
                      <div className="route-leg-endpoints"><b>{leg.from_name}</b><ArrowRight size={13} /><b>{leg.to_name}</b></div>
                      <select aria-label={`Transport from ${leg.from_name} to ${leg.to_name}`} value={leg.mode} onChange={event => setRouteLegDrafts(rows => rows.map((row, i) => i === index ? { ...row, mode: event.target.value } : row))}>
                        <option value="bus">🚌 PMPML bus</option>
                        <option value="metro">🚇 Pune Metro</option>
                        <option value="auto">🛺 Auto rickshaw</option>
                        <option value="taxi">🚕 Cab / taxi</option>
                        <option value="walk">🚶 Walk</option>
                        <option value="bike">🏍️ Two-wheeler</option>
                        <option value="other">🚏 Other</option>
                      </select>
                      <label>Fare (₹)
                        <input type="number" min="0" max="1000000" step="1" value={leg.cost_inr} onChange={event => setRouteLegDrafts(rows => rows.map((row, i) => i === index ? { ...row, cost_inr: event.target.value } : row))} placeholder="20" />
                      </label>
                      <input aria-label="Optional step notes" maxLength="500" value={leg.notes || ''} onChange={event => setRouteLegDrafts(rows => rows.map((row, i) => i === index ? { ...row, notes: event.target.value } : row))} placeholder="e.g. Take bus 24 to Swargate" />
                    </div>
                  ))}
                  <strong>Transit Step Sum: ₹{legSum}</strong>
                </section>

                <input value={tripTitle} onChange={e => setTripTitle(e.target.value)} placeholder="Name this route (e.g. Upper Indira to Shivajinagar)" />
                <textarea value={routeStory} onChange={e => setRouteStory(e.target.value)} maxLength={1000} placeholder="Add route tips or description (optional)" rows={2} />

                <div className="trip-save-fields">
                  <label>Save as
                    <select value={tripStatus} onChange={e => setTripStatus(e.target.value)}>
                      <option value="wishlisted">Wishlist</option>
                      <option value="planned">Planned trip</option>
                      <option value="completed">Completed ride</option>
                    </select>
                  </label>
                  {tripStatus === 'completed' && (
                    <label>Actual transit cost (₹)
                      <input type="number" min="0" value={actualTransportCost} onChange={e => setActualTransportCost(e.target.value)} placeholder={String(legSum)} />
                    </label>
                  )}
                </div>
                <div style={{ display: 'flex', gap: '6px' }}>
                  <select value={tripVisibility} onChange={e => setTripVisibility(e.target.value)}>
                    <option value="private">Private (Saved only)</option>
                    <option value="friends">Friends</option>
                    <option value="followers">Followers</option>
                    <option value="public">Everyone (Post to Routes)</option>
                  </select>
                  <button className="primary-button" onClick={createTrip}>{editingTripId ? 'Update route' : tripVisibility === 'private' ? 'Save trip' : 'Save & Post'}</button>
                </div>

                <label className="route-photo-picker">Attach a photo (optional, JPEG/PNG/WebP · max 8 MB)
                  <input key={routePhotoFile?.name || 'no-photo'} type="file" accept="image/jpeg,image/png,image/webp" onChange={event => {
                    const file = event.target.files?.[0]
                    if (!file) return
                    if (!file.type.startsWith('image/') || file.size > 8 * 1024 * 1024) { setError('Choose a JPEG, PNG, or WebP photo under 8 MB.'); return }
                    setRoutePhotoFile(file); setError('')
                  }} />
                </label>
                {routePhotoFile && <input value={routePhotoCaption} onChange={e => setRoutePhotoCaption(e.target.value)} maxLength={300} placeholder="Photo caption (optional)" />}
              </div>
            )}
          </aside>

          <div className="planner-map-panel">
            <MapView
              originPlace={originPlace}
              destinationPlace={destinationPlace}
              intermediateStops={intermediatePlaces}
              stops={routeStops}
              nearby={activeNearbyPlaces}
              geometry={routeResult?.route?.geometry}
              routeSummary={routeResult?.route}
              onSelectStart={place => {
                if (place.id && place.id !== 'custom-start') { setOrigin(place.id); setOriginCoords(null) }
                else { setOriginCoords({ latitude: place.latitude, longitude: place.longitude, name: place.name }); setOrigin('current-location') }
                setRouteError('')
              }}
              onSelectDestination={place => { if (place.id) setDestination(place.id); setRouteError('') }}
              onAddStop={place => addStop(place)}
            />
            <div className="map-badge"><span />OPENSTREETMAP · PUNE ROUTE</div>
            <div className="map-attribution">© OpenStreetMap contributors · OSRM Road Routing</div>
          </div>

          <aside className="planner-nearby">
            <div className="planner-tabs">
              <button type="button" className={`planner-tab-btn ${plannerTab === 'matches' ? 'active' : ''}`} onClick={() => setPlannerTab('matches')}>
                Best-Fit Routes ({(plannerMatches?.matched_routes?.length || 0) + (suggestedPlans.length || 0)})
              </button>
              <button type="button" className={`planner-tab-btn ${plannerTab === 'nearby' ? 'active' : ''}`} onClick={() => setPlannerTab('nearby')}>
                Nearby ({activeNearbyPlaces.length})
              </button>
              <button type="button" className={`planner-tab-btn ${plannerTab === 'expenses' ? 'active' : ''}`} onClick={() => setPlannerTab('expenses')}>
                Cost Est.
              </button>
            </div>

            {plannerTab === 'matches' ? (
              <div className="nearby-scroll">
                {!routeResult ? (
                  <div className="nearby-empty">
                    <Navigation size={22} />
                    <b>Pick Start & End to find matching routes</b>
                    <span>We will show posted community routes that fit your journey plus step-by-step Pune Bus, Metro & Auto directions.</span>
                  </div>
                ) : (
                  <>
                    {plannerMatches?.matched_routes?.length > 0 && (
                      <div className="planner-match-section">
                        <span className="section-label">POSTED COMMUNITY ROUTES</span>
                        {plannerMatches.matched_routes.map(match => {
                          const norm = normalizeTripForUI(match)
                          return (
                            <div className="planner-match-card" key={`pm-${norm.id}`}>
                              <div className="planner-match-top">
                                <b>{norm.title}</b>
                                <span className="fit-pill">{norm.fit_label}</span>
                              </div>
                              <small className="planner-match-author">By {norm.owner_name} · ₹{Math.round(norm.total_cost_inr)} · {(norm.route_distance_meters / 1000).toFixed(1)} km</small>
                              <div className="planner-match-steps">
                                {norm.legs.map((l, i) => (
                                  <div key={i} className="planner-match-step">
                                    <span>{getModeMeta(l.mode).icon}</span>
                                    <span>{l.instruction}</span>
                                  </div>
                                ))}
                              </div>
                              <div className="planner-match-actions">
                                <button type="button" className="primary-button" onClick={() => loadTripIntoPlanner(norm, false)}>Use & Customize</button>
                                <button type="button" className="outline-button" onClick={() => saveRoute(norm)}>Save Copy</button>
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    )}

                    <div className="planner-match-section">
                      <span className="section-label">SUGGESTED TRANSIT NAVIGATION</span>
                      {suggestedPlans.map(plan => (
                        <div className="planner-match-card" key={`sp-${plan.id}`}>
                          <div className="planner-match-top">
                            <b>{plan.title}</b>
                            <span className="leg-bubble-fare">₹{plan.total_cost_inr}</span>
                          </div>
                          <small className="planner-match-author">{plan.badge} · {plan.distance_km} km · ~{plan.duration_minutes} min</small>
                          <div className="planner-match-steps">
                            {(plan.display_steps || plan.legs.map(l => l.instruction)).map((txt, idx) => (
                              <div key={idx} className="planner-match-step">
                                <span className="leg-step-num">{idx + 1}</span>
                                <span>{txt}</span>
                              </div>
                            ))}
                          </div>
                          <button type="button" className="outline-button" onClick={() => applySuggestedPlan(plan)}>Apply Steps to Route</button>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </div>
            ) : plannerTab === 'nearby' ? (
              <>
                <div className="panel-header">
                  <div>
                    <span className="section-label">{routeResult ? 'ALONG THE ROUTE' : destinationPlace ? `NEAR ${destinationPlace.name.toUpperCase()}` : 'SUGGESTED PLACES'}</span>
                    <h2>Nearby places</h2>
                  </div>
                  <span className="radius-tag">{routeResult ? '1 km from road' : 'Within 3.5 km'}</span>
                </div>
                <p>{routeResult ? 'Click "Add to route" to include any spot as an intermediate stop.' : 'Select a start and destination to find places along the road.'}</p>
                {activeNearbyPlaces.length ? (
                  <div className="nearby-scroll">
                    {activeNearbyPlaces.map(place => (
                      <PlaceCard key={place.id} place={place} saved={saved.has(place.id)} compact onSave={() => toggleSave(place)} onPlan={() => addStop(place)} />
                    ))}
                  </div>
                ) : (
                  <div className="nearby-empty"><Compass size={22} /><b>Your route, your discoveries</b><span>Choose a start and destination to see nearby places.</span></div>
                )}
              </>
            ) : (
              <div className="expense-panel">
                <div className="panel-header">
                  <div><span className="section-label">COST ESTIMATION</span><h2>Trip Expenses</h2></div>
                  <span className="radius-tag">{routeResult ? 'Ready' : 'Pick Route'}</span>
                </div>
                {!routeResult ? (
                  <div className="nearby-empty">
                    <IndianRupee size={22} />
                    <b>Select Start & End to estimate costs</b>
                    <span>We compute PMPML bus, Pune Metro, Metered Auto, and Taxi fares with zero missing values.</span>
                  </div>
                ) : (
                  <>
                    <div className="expense-mode-picker">
                      <button type="button" className={`preset-chip ${costMode === 'pmpml_bus' ? 'active' : ''}`} onClick={() => applyModeFaresToSteps('pmpml_bus')}>🚌 PMPML Bus</button>
                      <button type="button" className={`preset-chip ${costMode === 'metered_auto' ? 'active' : ''}`} onClick={() => applyModeFaresToSteps('metered_auto')}>🛺 Metered Auto</button>
                      <button type="button" className={`preset-chip ${costMode === 'metered_taxi' ? 'active' : ''}`} onClick={() => applyModeFaresToSteps('metered_taxi')}>🚕 Metered Taxi</button>
                      <button type="button" className={`preset-chip ${costMode === 'custom_estimate' ? 'active' : ''}`} onClick={() => setCostMode('custom_estimate')}>✏️ Custom</button>
                    </div>

                    {costMode === 'pmpml_bus' && (
                      <div className="bus-estimate-card">
                        <b>PMPML Bus Estimate: ₹{busEstimate?.fare_inr ?? busEstimate?.fallback_fare_inr ?? 20}</b>
                        <small>
                          {busEstimate?.available
                            ? `Scheduled GTFS timetable (valid through ${busEstimate.feed_end_date})`
                            : 'Calculated from PMPML 11-stage distance fare chart for this road distance.'}
                        </small>
                        {busEstimate?.legs?.map(leg => (
                          <div className="gtfs-leg-summary" key={leg.leg}>
                            <b>{leg.origin} → {leg.destination}: ₹{leg.fare_inr}</b>
                            {leg.rides.map((ride, index) => (
                              <small key={`${leg.leg}-${index}`}>Bus {ride.route}: {ride.board_stop} → {ride.alight_stop} · {ride.distance_km} km · ₹{ride.fare_inr}</small>
                            ))}
                          </div>
                        ))}
                      </div>
                    )}
                    {costMode === 'metered_auto' && (
                      <div className="bus-estimate-card">
                        <b>Pune Metered Auto: ₹{autoNightFare ? autoEstimate?.night_fare_inr : autoEstimate?.day_fare_inr}</b>
                        <small>{autoEstimate?.basis}</small>
                        <label className="night-fare-toggle">
                          <input type="checkbox" checked={autoNightFare} onChange={e => setAutoNightFare(e.target.checked)} />
                          Apply 25% midnight surcharge (12:00 am–5:00 am)
                        </label>
                      </div>
                    )}
                    {costMode === 'metered_taxi' && (
                      <div className="bus-estimate-card">
                        <b>Pune Metered Taxi: ₹{taxiEstimate?.fare_inr}</b>
                        <small>{taxiEstimate?.basis}</small>
                      </div>
                    )}
                    {costMode === 'custom_estimate' && (
                      <div className="expense-card">
                        <div className="expense-field">
                          <label>Custom Transport Quote (₹)</label>
                          <input type="number" min="0" max="100000" value={customTransportCost} onChange={e => setCustomTransportCost(e.target.value)} placeholder={String(legSum)} />
                        </div>
                      </div>
                    )}

                    <div className="expense-card">
                      <div className="expense-field">
                        <label>Tolls / Parking / Entry Fees (₹)</label>
                        <input type="number" min="0" value={parkingTolls} onChange={e => setParkingTolls(Math.max(0, Number(e.target.value)))} />
                      </div>
                    </div>

                    <div className="expense-card">
                      <div className="expense-row"><span>Total Distance:</span><b>{distanceKm.toFixed(2)} km</b></div>
                      <div className="expense-row"><span>Provider Estimate ({costMode.replace('_', ' ')}):</span><b>₹{selectedTravelCost}</b></div>
                      <div className="expense-row"><span>Your Travel Steps Sum ({routeLegDrafts.length} leg{routeLegDrafts.length === 1 ? '' : 's'}):</span><b>₹{legSum}</b></div>
                      <div className="expense-row"><span>Tolls / Misc:</span><b>₹{Number(parkingTolls || 0)}</b></div>
                      <div className="expense-total"><span>Total Trip Cost:</span><span>₹{totalExpense}</span></div>
                    </div>
                  </>
                )}
              </div>
            )}
          </aside>
        </section>
      )}

      {/* ── 4. SAVED SCREEN (BOTH SAVED TRIPS & SAVED PLACES) ── */}
      {screen === 'saved' && (
        <section className="content-area">
          <div className="content-heading">
            <div>
              <span className="section-label">YOUR SAVED COLLECTION</span>
              <h2>Saved Trips & Places</h2>
              <p>Find all places you bookmarked and trips you saved, customized, wishlisted, or completed.</p>
            </div>
            <button className="primary-button" onClick={() => startNewTrip(false)}><Route size={15} /> Plan a new trip</button>
          </div>

          <div className="sub-tab-bar">
            <button type="button" className={`sub-tab-btn ${savedTab === 'trips' ? 'active' : ''}`} onClick={() => setSavedTab('trips')}>
              Saved Trips & Routes ({myTrips.length})
            </button>
            <button type="button" className={`sub-tab-btn ${savedTab === 'places' ? 'active' : ''}`} onClick={() => setSavedTab('places')}>
              Saved Places ({savedPlaces.length})
            </button>
          </div>

          {savedTab === 'trips' ? (
            <>
              <div className="finder-quick-examples" style={{ marginBottom: '14px' }}>
                <span>Filter status:</span>
                {[['all', 'All'], ['planned', 'Planned'], ['completed', 'Completed'], ['wishlisted', 'Wishlist']].map(([k, lbl]) => (
                  <button key={k} type="button" className={`start-chip ${savedTripFilter === k ? 'active-filter-chip' : ''}`} onClick={() => setSavedTripFilter(k)}>{lbl}</button>
                ))}
              </div>
              {myTripsLoading ? (
                <div className="loading-panel"><span className="spinner" /> Loading your saved trips…</div>
              ) : filteredSavedTrips.length > 0 ? (
                <div className="trip-feed">
                  {filteredSavedTrips.map(trip => (
                    <TripCard
                      key={trip.id}
                      trip={trip}
                      token={token}
                      currentUserId={user.id}
                      onLike={() => toggleLike(trip)}
                      onOpen={() => loadTripIntoPlanner(trip, false)}
                      onEdit={() => editTripInPlanner(trip)}
                      onDelete={() => deleteMyTrip(trip.id)}
                      onPublish={() => updateMyTrip(trip.id, { visibility: 'public' })}
                      onStatusChange={nextStatus => updateMyTrip(trip.id, { status: nextStatus })}
                      actualDraftValue={tripActualDrafts[trip.id]}
                      onActualDraftChange={val => setTripActualDrafts(old => ({ ...old, [trip.id]: val }))}
                      onSaveActualCost={() => updateMyTrip(trip.id, { actual_transport_cost_inr: tripActualDrafts[trip.id] === '' || tripActualDrafts[trip.id] == null ? null : Number(tripActualDrafts[trip.id]) })}
                    />
                  ))}
                </div>
              ) : (
                <div className="empty-panel">
                  <span className="empty-icon"><Route /></span>
                  <h3>No saved trips in this view</h3>
                  <p>Save a route from the Routes feed or create one in Route Planner.</p>
                  <button className="primary-button" onClick={() => setScreen('community')}>Browse Routes<ArrowRight size={15} /></button>
                </div>
              )}
            </>
          ) : savedPlaces.length ? (
            <div className="place-grid">
              {savedPlaces.map(place => (
                <PlaceCard key={place.id} place={place} saved onSave={() => toggleSave(place)} onPlanTo={() => planTo(place)} onPlan={() => addStop(place)} onVisit={() => markVisited(place)} />
              ))}
            </div>
          ) : (
            <div className="empty-panel">
              <span className="empty-icon"><Bookmark /></span>
              <h3>Your saved places live here</h3>
              <p>Use the Save button on any place card in Explore to keep it close.</p>
              <button className="primary-button" onClick={() => setScreen('explore')}>Explore Pune<ArrowRight size={15} /></button>
            </div>
          )}
        </section>
      )}

      {/* ── FRIENDS FEED SCREEN ── */}
      {screen === 'friends' && (
        <section className="content-area social-area">
          <div className="content-heading">
            <div><span className="section-label">PEOPLE & PLACES</span><h2>Friends feed</h2><p>Routes from people you’ve added as friends.</p></div>
            <button className="outline-button" onClick={() => setScreen('add-friends')}><UserPlus size={15} />Discover people</button>
          </div>
          {requests.length > 0 && (
            <div className="requests-panel">
              <div><span className="section-label">WAITING FOR YOU</span><h3>Friend requests <span>{requests.length}</span></h3></div>
              {requests.map(request => (
                <div className="request-row" key={request.friendship_id}>
                  <span className="mini-avatar">{request.display_name.slice(0, 1)}</span>
                  <div><b>{request.display_name}</b><small>wants to connect</small></div>
                  <button className="accept-button" onClick={() => respondRequest(request.friendship_id, 'accepted')}><Check size={14} />Accept</button>
                  <button className="decline-button" onClick={() => respondRequest(request.friendship_id, 'rejected')}><X size={14} />Decline</button>
                </div>
              ))}
            </div>
          )}
          <FriendSuggestions people={friendSuggestions} addingId={addingFriendId} onAdd={addDemoFriend} />
          {busy ? (
            <div className="loading-panel"><span className="spinner" />Gathering shared routes…</div>
          ) : feed.length ? (
            <div className="trip-feed">
              {feed.map(trip => <TripCard key={trip.id} trip={trip} token={token} currentUserId={user.id} onLike={() => toggleLike(trip)} onSave={() => saveRoute(trip)} onOpen={() => loadTripIntoPlanner(trip, false)} />)}
            </div>
          ) : (
            <div className="empty-panel"><span className="empty-icon"><UsersRound /></span><h3>No friend routes yet</h3><p>Add a demo explorer above or connect with travelers in Discover.</p><button className="primary-button" onClick={() => setScreen('add-friends')}>Discover travelers<ArrowRight size={15} /></button></div>
          )}
        </section>
      )}

      {/* ── 6. DISCOVER SCREEN (FOLLOW TRAVELERS + FRIENDS) ── */}
      {screen === 'add-friends' && (
        <section className="content-area add-friends-area">
          <div className="content-heading">
            <div><span className="section-label">COMMUNITY NETWORK</span><h2>Discover travelers</h2><p>Follow travelers to see their routes and step-by-step transit guides in your Routes feed.</p></div>
          </div>

          <div className="sub-tab-bar">
            <button type="button" className={`sub-tab-btn ${discoverTab === 'follow' ? 'active' : ''}`} onClick={() => setDiscoverTab('follow')}>
              Follow Travelers ({communityPeople.length})
            </button>
            <button type="button" className={`sub-tab-btn ${discoverTab === 'friends' ? 'active' : ''}`} onClick={() => setDiscoverTab('friends')}>
              Friend Requests & Friends ({requests.length})
            </button>
          </div>

          {discoverTab === 'follow' ? (
            <>
              <form className="friend-search" onSubmit={searchCommunityPeople}>
                <label className="search-input"><Search size={17} /><input value={communityQuery} onChange={e => setCommunityQuery(e.target.value)} placeholder="Search travelers by name..." /></label>
                <button className="primary-button">Search<ArrowRight size={15} /></button>
              </form>
              {communityPeople.length > 0 ? (
                <div className="people-network-grid">
                  {communityPeople.map(person => (
                    <div className="people-network-card" key={person.id}>
                      <span className="person-avatar">{person.display_name.slice(0, 1).toUpperCase()}</span>
                      <div>
                        <b>{person.display_name}</b>
                        <small>
                          {person.follower_count} follower{person.follower_count === 1 ? '' : 's'}
                          {person.route_count != null ? ` · ${person.route_count} route${person.route_count === 1 ? '' : 's'}` : ''}
                          {person.travel_style ? ` · ${person.travel_style}` : ''}
                        </small>
                      </div>
                      <button
                        type="button"
                        className={person.following ? 'outline-button' : 'primary-button'}
                        onClick={() => toggleFollowById(person.id, person.following)}
                      >
                        {person.following ? <><Check size={13} /> Following</> : <><UserPlus size={13} /> Follow</>}
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="empty-search">No matching travelers found.</div>
              )}
            </>
          ) : (
            <>
              <form className="friend-search" onSubmit={searchPeople}>
                <label className="search-input"><Search size={17} /><input minLength={2} value={friendQuery} onChange={e => setFriendQuery(e.target.value)} placeholder="Name or email address" /></label>
                <button className="primary-button">Find friend<ArrowRight size={15} /></button>
              </form>
              {requests.length > 0 && (
                <div className="requests-panel" style={{ marginBottom: '14px' }}>
                  <div><span className="section-label">INCOMING</span><h3>Friend requests ({requests.length})</h3></div>
                  {requests.map(request => (
                    <div className="request-row" key={request.friendship_id}>
                      <span className="mini-avatar">{request.display_name.slice(0, 1)}</span>
                      <div><b>{request.display_name}</b><small>wants to connect</small></div>
                      <button className="accept-button" onClick={() => respondRequest(request.friendship_id, 'accepted')}><Check size={14} />Accept</button>
                      <button className="decline-button" onClick={() => respondRequest(request.friendship_id, 'rejected')}><X size={14} />Decline</button>
                    </div>
                  ))}
                </div>
              )}
              <FriendSuggestions people={friendSuggestions} addingId={addingFriendId} onAdd={addDemoFriend} />
              {friendResults.length > 0 && (
                <div className="people-list">
                  {friendResults.map(person => (
                    <div className="person-row" key={person.id}>
                      <span className="person-avatar">{person.display_name.slice(0, 1)}</span>
                      <div className="person-details">
                        <b>{person.display_name}</b>
                        <small>{person.friendship_status === 'accepted' ? 'You are friends' : person.friendship_status === 'pending' ? person.request_sent_by_me ? 'Request sent' : 'They sent you a request' : 'TravelingFox member'}</small>
                      </div>
                      {!person.friendship_status && <button className="outline-button" onClick={() => sendRequest(person.id)}><UserPlus size={15} />Add friend</button>}
                      {person.friendship_status === 'pending' && !person.request_sent_by_me && <button className="primary-button" onClick={() => respondRequest(person.friendship_id, 'accepted')}><Check size={15} />Accept</button>}
                      {person.friendship_status === 'accepted' && <span className="friend-status"><Check size={15} />Friends</span>}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </section>
      )}

      {/* ── 5. PROFILE SCREEN ── */}
      {screen === 'profile' && (
        <section className="content-area profile-area">
          <div className="content-heading">
            <div><span className="section-label">YOUR ACCOUNT</span><h2>Profile & routes</h2><p>Edit your profile, manage your routes, and check your followers and following.</p></div>
            <button className="primary-button" onClick={() => setShowPostModal(true)}><Send size={14} /> Post a Route</button>
          </div>

          <div className="profile-stats-row">
            <div className="profile-stat-box"><span className="profile-stat-number">{myTrips.length}</span><span className="profile-stat-label">Routes</span></div>
            <div className="profile-stat-box"><span className="profile-stat-number">{mySocial.follower_count}</span><span className="profile-stat-label">Followers</span></div>
            <div className="profile-stat-box"><span className="profile-stat-number">{mySocial.following_count}</span><span className="profile-stat-label">Following</span></div>
            <div className="profile-stat-box"><span className="profile-stat-number">{visits.length}</span><span className="profile-stat-label">Visited</span></div>
          </div>

          <div className="profile-grid">
            <section className="profile-panel">
              <div className="profile-ident">
                <span className="profile-big-avatar">{user.display_name.slice(0, 1).toUpperCase()}</span>
                <div><span className="section-label">TRAVEL NOTEBOOK</span><h3>{user.display_name}</h3><p>{user.email}</p></div>
              </div>
              <form className="profile-form" onSubmit={updateProfileHandler}>
                <label>Display name<input required minLength={2} maxLength={80} value={profileName} onChange={e => setProfileName(e.target.value)} /></label>
                <button className="primary-button">Save profile<Check size={15} /></button>
              </form>
              <button className="outline-button preference-edit" onClick={() => { setReturnScreen('profile'); setScreen('onboarding') }}><Settings2 size={16} />Edit interests and pace</button>
              <button className="signout-link" style={{ marginTop: '12px' }} onClick={logout}><LogOut size={15} />Sign out</button>
            </section>

            <section className="profile-panel">
              <div className="sub-tab-bar" style={{ marginTop: 0 }}>
                <button type="button" className={`sub-tab-btn ${profileTab === 'routes' ? 'active' : ''}`} onClick={() => setProfileTab('routes')}>My Routes ({myTrips.length})</button>
                <button type="button" className={`sub-tab-btn ${profileTab === 'network' ? 'active' : ''}`} onClick={() => setProfileTab('network')}>Followers & Following</button>
                <button type="button" className={`sub-tab-btn ${profileTab === 'visits' ? 'active' : ''}`} onClick={() => setProfileTab('visits')}>Visited ({visits.length})</button>
              </div>

              {profileTab === 'routes' && (
                myTrips.length ? (
                  <div className="trip-feed" style={{ gridTemplateColumns: '1fr' }}>
                    {myTrips.map(trip => (
                      <TripCard
                        key={trip.id}
                        trip={trip}
                        token={token}
                        currentUserId={user.id}
                        onEdit={() => editTripInPlanner(trip)}
                        onOpen={() => loadTripIntoPlanner(trip, false)}
                        onDelete={() => deleteMyTrip(trip.id)}
                        onPublish={() => updateMyTrip(trip.id, { visibility: 'public' })}
                      />
                    ))}
                  </div>
                ) : (
                  <div className="no-visits">
                    You haven’t saved or posted a route yet. <button className="text-button" onClick={() => setShowPostModal(true)}>Post a route now →</button>
                  </div>
                )
              )}

              {profileTab === 'network' && (
                <div className="profile-social-lists" style={{ marginTop: 0 }}>
                  <div>
                    <b>Followers ({mySocial.follower_count})</b>
                    {mySocial.followers.length ? mySocial.followers.map(person => (
                      <div key={person.id} className="network-mini-row">
                        <span>{person.display_name}</span>
                        <button type="button" className="text-button" onClick={() => toggleFollowById(person.id, person.is_following)}>
                          {person.is_following ? 'Following' : 'Follow back'}
                        </button>
                      </div>
                    )) : <small>No followers yet.</small>}
                  </div>
                  <div>
                    <b>Following ({mySocial.following_count})</b>
                    {mySocial.following.length ? mySocial.following.map(person => (
                      <div key={person.id} className="network-mini-row">
                        <span>{person.display_name}</span>
                        <button type="button" className="text-button" onClick={() => toggleFollowById(person.id, true)}>Unfollow</button>
                      </div>
                    )) : <small>Discover travelers to follow.</small>}
                  </div>
                </div>
              )}

              {profileTab === 'visits' && (
                visits.length ? (
                  <div className="visit-list">
                    {visits.map(visit => (
                      <div className="visit-row" key={visit.id}>
                        <span><MapPin size={15} /></span>
                        <div><b>{visit.name}</b><small>{visit.visit_date || 'Date not recorded'} · {categoryLabels(visit.category)}</small></div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="no-visits">No visits recorded yet. Mark a place as visited from Explore.</div>
                )
              )}
            </section>
          </div>
          <div className="demo-account-note"><Sparkles size={16} /><span>Sample community profiles are clearly labelled. Demo accounts cannot sign in.</span></div>
        </section>
      )}

      <PostRouteModal
        open={showPostModal}
        onClose={() => setShowPostModal(false)}
        places={places}
        token={token}
        initialOrigin={findOriginId || origin}
        initialDestination={findDestId || destination}
        onPublished={() => {
          refreshMyTrips()
          refreshCommunity()
          setScreen('community')
          setNotice('Your route has been published to the Community Routes feed!')
        }}
      />

      <footer className="app-footer">
        <span className="brand-glyph small">f</span><b>travelingFox</b><span className="footer-separator" />A travel discovery & transit hub for Pune<span className="footer-spacer" />
        <button onClick={() => { setReturnScreen('profile'); setScreen('onboarding') }}>Edit feed preferences</button>
      </footer>
    </main>
  )
}
