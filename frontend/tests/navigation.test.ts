import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  getLogoDestination,
  getUserDietBadgeLabel,
  isPublicChromePath,
} from '../src/utils/navigation.ts'

test('isPublicChromePath identifies public landing and auth routes only', () => {
  assert.equal(isPublicChromePath('/'), true)
  assert.equal(isPublicChromePath('/login'), true)
  assert.equal(isPublicChromePath('/login/'), true)
  assert.equal(isPublicChromePath('/signup'), true)
  assert.equal(isPublicChromePath('/signup/'), true)

  assert.equal(isPublicChromePath('/discover'), false)
  assert.equal(isPublicChromePath('/search'), false)
  assert.equal(isPublicChromePath('/chat'), false)
  assert.equal(isPublicChromePath('/orders'), false)
  assert.equal(isPublicChromePath('/profile'), false)
  assert.equal(isPublicChromePath('/checkout'), false)
  assert.equal(isPublicChromePath('/restaurants/R001'), false)
  assert.equal(isPublicChromePath('/project-walkthrough'), false)
})

test('logo destination is context-aware for logged-out and authenticated users', () => {
  // Public landing, Login, Sign Up ALWAYS navigate logo to / (even when authenticated)
  for (const path of ['/', '/login', '/signup']) {
    assert.equal(getLogoDestination(path, false), '/', `logged-out ${path}`)
    assert.equal(getLogoDestination(path, true), '/', `authenticated ${path}`)
  }

  // Authenticated pages navigate logo to /discover
  for (const path of [
    '/discover',
    '/search',
    '/chat',
    '/orders',
    '/orders/ORD-123',
    '/profile',
    '/checkout',
    '/restaurants/R001',
    '/project-walkthrough',
  ]) {
    assert.equal(getLogoDestination(path, true), '/discover', `authenticated ${path}`)
    assert.equal(getLogoDestination(path, false), '/', `logged-out ${path}`)
  }
})

test('getUserDietBadgeLabel uses actual user profile diet and vegan flag', () => {
  assert.equal(getUserDietBadgeLabel('veg', false), 'VEG')
  assert.equal(getUserDietBadgeLabel('veg', true), 'VEGAN')
  assert.equal(getUserDietBadgeLabel('jain', false), 'JAIN')
  assert.equal(getUserDietBadgeLabel('egg', false), 'EGG')
  assert.equal(getUserDietBadgeLabel('nonveg', false), 'NONVEG')
  assert.equal(getUserDietBadgeLabel(null, false), 'VEG')
})
