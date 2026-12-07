import test from 'node:test'
import assert from 'node:assert/strict'
import { fetchWithFirebaseAuth } from '../src/api.js'

const response = status => new Response(JSON.stringify({ detail: 'test' }), {
  status,
  headers: { 'Content-Type': 'application/json' },
})

test('expired Firebase token is refreshed and the API request is retried once in bearer mode', async () => {
  const tokenCalls = []
  const user = { async getIdToken(forceRefresh = false) { tokenCalls.push(forceRefresh); return forceRefresh ? 'fresh-token' : 'expired-token' } }
  const requests = []
  const fetcher = async (url, init) => {
    requests.push({ url, authorization: new Headers(init.headers).get('Authorization') })
    return response(requests.length === 1 ? 401 : 200)
  }
  const result = await fetchWithFirebaseAuth('/api/auth/profile', {}, { currentUser: user }, fetcher, undefined, true)
  assert.equal(result.status, 200)
  assert.deepEqual(tokenCalls, [false, true])
  assert.deepEqual(requests.map(item => item.authorization), ['Bearer expired-token', 'Bearer fresh-token'])
})

test('a second 401 does not cause an unbounded refresh loop', async () => {
  let calls = 0
  const user = { async getIdToken() { return `token-${++calls}` } }
  const fetcher = async () => response(401)
  const result = await fetchWithFirebaseAuth('/api/auth/profile', {}, { currentUser: user }, fetcher, undefined, true)
  assert.equal(result.status, 401)
  assert.equal(calls, 2)
})

test('session cookie mode refreshes session once on 401 without bearer header on initial request', async () => {
  const tokenCalls = []
  const user = { async getIdToken(forceRefresh = false) { tokenCalls.push(forceRefresh); return 'fresh-token' } }
  const calls = []
  const fetcher = async (url, init) => {
    calls.push({ url, method: init?.method || 'GET', auth: new Headers(init?.headers).get('Authorization') })
    if (url.endsWith('/api/auth/session')) return response(200)
    return response(calls.filter(c => c.url === '/api/private').length === 1 ? 401 : 200)
  }
  const result = await fetchWithFirebaseAuth('/api/private', {}, { currentUser: user }, fetcher, undefined, false)
  assert.equal(result.status, 200)
  assert.deepEqual(tokenCalls, [true])
  assert.equal(calls[0].auth, null)
  assert.ok(calls.some(c => c.url.endsWith('/api/auth/session') && c.method === 'POST'))
})
