const configuredApiBase = import.meta.env?.VITE_API_BASE_URL || 'http://localhost:8000'
export const API_BASE = (() => {
  if (typeof window === 'undefined' || import.meta.env?.MODE === 'production') return configuredApiBase
  try {
    const apiUrl = new URL(configuredApiBase)
    const pageHost = window.location.hostname
    if (['localhost', '127.0.0.1'].includes(pageHost) && ['localhost', '127.0.0.1'].includes(apiUrl.hostname)) {
      apiUrl.hostname = pageHost
    }
    return apiUrl.toString().replace(/\/$/, '')
  } catch { return configuredApiBase }
})()
import { auth } from './firebase.js'

export async function fetchWithFirebaseAuth(url, init, firebaseAuth = auth, fetchImpl = fetch, fallbackToken, useBearer = false) {
  const user = firebaseAuth?.currentUser
  const initialToken = useBearer ? (user ? await user.getIdToken(false) : fallbackToken) : null
  const send = currentToken => {
    const headers = new Headers(init?.headers || {})
    if (currentToken) headers.set('Authorization', `Bearer ${currentToken}`)
    else headers.delete('Authorization')
    return fetchImpl(url, { ...init, headers, credentials: 'include' })
  }
  let response = await send(initialToken)
  if (response.status === 401 && user) {
    const refreshedToken = await user.getIdToken(true)
    if (useBearer) {
      response = await send(refreshedToken)
    } else {
      try {
        const sessionResponse = await fetchImpl(`${API_BASE}/api/auth/session`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${refreshedToken}`, Accept: 'application/json' },
          credentials: 'include',
        })
        response = sessionResponse.ok ? await send(null) : await send(refreshedToken)
        if (response.status === 401 && sessionResponse.ok) response = await send(refreshedToken)
      } catch {
        response = await send(refreshedToken)
      }
    }
  }
  return response
}

export async function clearSession() {
  try {
    await fetch(`${API_BASE}/api/auth/session`, { method: 'DELETE', credentials: 'include' })
  } catch {
    // Ignore network error on logout
  }
}

export async function api(path, { token, method = 'GET', body, signal } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const requestBody = body === undefined ? undefined : JSON.stringify(body)
  let response
  try {
    const usesFirebaseBearer = path === '/api/auth/profile' || (path === '/api/auth/session' && method === 'POST')
    response = await fetchWithFirebaseAuth(`${API_BASE}${path}`, { method, headers, body: requestBody, signal }, auth, fetch, token, usesFirebaseBearer)
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error(`Cannot reach travelingFox API at ${API_BASE}. Start the FastAPI backend and check VITE_API_BASE_URL.`)
  }
  let data = null
  try { data = await response.json() } catch { /* Empty response */ }
  if (!response.ok) {
    const error = new Error(data?.detail || `${response.status} ${response.statusText}`)
    error.status = response.status
    error.path = path
    throw error
  }
  return data
}

export async function uploadTripPhoto(path, file, caption = '', token) {
  const headers = { 'Content-Type': file.type, 'X-Photo-Caption': encodeURIComponent(caption.slice(0, 300)) }
  const response = await fetchWithFirebaseAuth(`${API_BASE}${path}`, { method: 'POST', headers, body: file }, auth, fetch, token, false)
  let data = null
  try { data = await response.json() } catch { /* Empty response */ }
  if (!response.ok) throw new Error(data?.detail || `${response.status} ${response.statusText}`)
  return data
}

export const mapsSearchUrl = place => {
  const query = new URLSearchParams({ api: '1', query: `${place.latitude},${place.longitude}` })
  return `https://www.google.com/maps/search/?${query.toString()}`
}
