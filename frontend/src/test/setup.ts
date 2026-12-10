// Runs before every test file.

import '@testing-library/jest-dom/vitest' // adds matchers such as toBeInTheDocument()
import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(() => {
  cleanup() // unmount what the test rendered
  localStorage.clear() // no demo sign-in leaks into the next test
  window.location.hash = ''
})
