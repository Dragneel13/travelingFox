import test from 'node:test'
import assert from 'node:assert/strict'
import { mapsSearchUrl } from '../src/api.js'

test('Google Maps search link uses the place coordinates', () => {
  const url = new URL(mapsSearchUrl({ latitude: 18.5193863, longitude: 73.8553472 }))
  assert.equal(url.origin + url.pathname, 'https://www.google.com/maps/search/')
  assert.equal(url.searchParams.get('api'), '1')
  assert.equal(url.searchParams.get('query'), '18.5193863,73.8553472')
})
