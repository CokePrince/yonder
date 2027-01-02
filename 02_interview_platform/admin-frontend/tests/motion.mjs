// Run separately from recording and the browser matrix to avoid measuring the encoder.
import assert from 'node:assert/strict'
import { preview } from 'vite'
import { launch } from './browser.mjs'

const server = await preview({ preview: { host: '127.0.0.1', port: 0, open: false } })
const browser = await launch()
try {
  for (const mobile of [false, true]) {
    const viewport = mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 }
    const page = await browser.newPage({
      viewport,
      deviceScaleFactor: mobile ? 2 : 1,
      hasTouch: mobile,
      isMobile: mobile,
      reducedMotion: 'no-preference',
    })
    await page.goto('http://127.0.0.1:' + server.httpServer.address().port)
    await page.locator('.pigments[data-pigment=ready]').waitFor({ timeout: 10000 })
    const pigment = await page.evaluate(() => Math.round(performance.now()))
    await page.waitForTimeout(1350)
    const stats = await page.evaluate(async () => {
      const surface = document.querySelector('.ink-figure')
      const read = () =>
        [...surface.querySelectorAll('.field-label strong')].map((el) => Number(el.textContent))
      const full = read()
      const frames = new Set()
      const steps = []
      const start = performance.now()
      document.querySelector('.playback button').click()
      let last = 0,
        end = 0
      await new Promise((resolve) => {
        function tick(now) {
          if (last) steps.push(now - last)
          last = now
          if (surface.dataset.active === 'true') frames.add(read().join(','))
          else if (frames.size && !end) end = now
          if ((end && now - end >= 800) || now - start > 30000) resolve()
          else requestAnimationFrame(tick)
        }
        requestAnimationFrame(tick)
      })
      steps.sort((a, b) => a - b)
      const percentile = (q) => Number(steps[Math.floor(steps.length * q)].toFixed(1))
      return {
        full,
        final: read(),
        states: frames.size,
        atRest: !document.getAnimations().some((a) => a.playState === 'running'),
        durationMs: Math.round(end - start),
        samples: steps.length,
        medianMs: percentile(0.5),
        p95Ms: percentile(0.95),
        over50Ms: steps.filter((x) => x > 50).length,
      }
    })
    assert(stats.durationMs > 0, 'Playback did not stop')
    assert(stats.states >= 20, 'Expected a sequence of distinct sample counts')
    assert.deepEqual(stats.final, stats.full)
    assert(stats.atRest, 'Animations should stop after reaching the full sample')
    console.log({ viewport, pigmentReadyByMs: pigment, ...stats })
    await page.close()
  }
} finally {
  await browser.close()
  await new Promise((resolve) => server.httpServer.close(resolve))
}
