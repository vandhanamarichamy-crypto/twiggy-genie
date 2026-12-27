import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  formatAllergenLabel,
  formatAllergenList,
  formatDeliveryDestination,
} from '../src/utils/allergens.ts'

test('formatAllergenLabel formats dataset allergen keys into readable labels', () => {
  assert.equal(formatAllergenLabel('tree_nut'), 'Tree Nuts')
  assert.equal(formatAllergenLabel('peanut'), 'Peanut')
  assert.equal(formatAllergenLabel('dairy'), 'Dairy')
  assert.equal(formatAllergenLabel('gluten'), 'Gluten')
  assert.equal(formatAllergenList(['tree_nut', 'peanut']), 'Tree Nuts, Peanut')
})

test('formatDeliveryDestination avoids duplicating city when already inside address', () => {
  assert.equal(
    formatDeliveryDestination('12 MG Road, Bengaluru', 'Bengaluru'),
    '12 MG Road, Bengaluru',
  )
  assert.equal(
    formatDeliveryDestination('12 MG Road, bengaluru', 'Bengaluru'),
    '12 MG Road, bengaluru',
  )
  assert.equal(
    formatDeliveryDestination('Flat 203, Indiranagar', 'Bengaluru'),
    'Flat 203, Indiranagar, Bengaluru',
  )
  assert.equal(formatDeliveryDestination('', 'Mumbai'), 'Mumbai')
})
