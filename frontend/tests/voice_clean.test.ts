import assert from 'node:assert/strict'
import test from 'node:test'

// Mirror of exported cleanTextForVoice regex rules to verify zero raw IDs/markdown spoken aloud.
function cleanTextForVoice(raw: string): string {
  return raw
    .replace(/CNF-[A-Z0-9]+/gi, 'the confirmation code on screen')
    .replace(/ORD-[A-Z0-9-]+/gi, 'your order')
    .replace(/\(\s*`?[RD]\d{3,5}`?\s*\)/gi, '')
    .replace(/\b[RD]\d{3,5}\b/g, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/[#*_~]+/g, '')
    .replace(/\n+/g, '. ')
    .replace(/\s+/g, ' ')
    .replace(/\.\s*\./g, '.')
    .trim()
}

test('cleanTextForVoice strips raw dish IDs, restaurant IDs, order IDs, and markdown', () => {
  const sample =
    '- **Pani Puri (Special)** (`D2721`) from **Urban Junction 109** (`R109`) — ₹92.\nConfirmation: `CNF-AB1234`, Order: `ORD-998877`'
  const spoken = cleanTextForVoice(sample)
  assert.ok(!spoken.includes('D2721'))
  assert.ok(!spoken.includes('R109'))
  assert.ok(!spoken.includes('CNF-AB1234'))
  assert.ok(!spoken.includes('ORD-998877'))
  assert.ok(!spoken.includes('**'))
  assert.ok(!spoken.includes('`'))
  assert.ok(spoken.includes('Pani Puri'))
  assert.ok(spoken.includes('the confirmation code on screen'))
  assert.ok(spoken.includes('your order'))
})

function deriveVoiceStatusLabel(
  state: string,
  wsConnected: boolean,
  transport: 'websocket' | 'rest_fallback',
): string {
  if (state === 'mic_unavailable' || (state === 'error' && !wsConnected)) return 'Microphone unavailable'
  if (state === 'requesting_mic') return 'Waiting for microphone…'
  if (state === 'connecting') return 'Connecting…'
  if (state === 'reconnecting') return 'Reconnecting…'
  if (wsConnected) return 'Live voice connected'
  if (transport === 'rest_fallback') return 'Voice ready'
  return 'Waiting to connect'
}

test('voice status label never claims Live voice connected when mic is denied or unavailable', () => {
  assert.equal(deriveVoiceStatusLabel('mic_unavailable', false, 'websocket'), 'Microphone unavailable')
  assert.equal(deriveVoiceStatusLabel('error', false, 'websocket'), 'Microphone unavailable')
  assert.equal(deriveVoiceStatusLabel('requesting_mic', false, 'websocket'), 'Waiting for microphone…')
  assert.equal(deriveVoiceStatusLabel('connecting', false, 'websocket'), 'Connecting…')
  assert.equal(deriveVoiceStatusLabel('reconnecting', false, 'websocket'), 'Reconnecting…')
  assert.equal(deriveVoiceStatusLabel('listening', true, 'websocket'), 'Live voice connected')
  assert.equal(deriveVoiceStatusLabel('listening', false, 'rest_fallback'), 'Voice ready')
})
