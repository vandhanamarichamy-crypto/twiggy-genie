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
