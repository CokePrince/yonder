import { chromium } from 'playwright'
import assert from 'node:assert/strict'

export async function launch(args = []) {
  for (const channel of ['chrome', 'msedge', undefined]) {
    try {
      return await chromium.launch({ channel, headless: true, args })
    } catch {}
  }
  throw Error('Install Chrome, Edge or run npx playwright install chromium')
}
export function inspect(page, issues, expectedMissing = () => false) {
  page.setDefaultTimeout(5500)
  page.on('pageerror', (e) => issues.push(e.message))
  page.on('console', (m) => {
    if (expectedMissing(m.location().url) && m.text().includes('404')) return
    if (m.type() === 'error') issues.push(m.text())
  })
  page.on('response', (r) => {
    if (r.status() === 404 && expectedMissing(r.url())) return
    if (r.status() >= 400) issues.push(r.status() + ' ' + r.url())
  })
  return {
    click: async (name) => {
      const dialog = page.locator('dialog[open]').last()
      const view = (await dialog.count()) ? dialog : page
      await view.getByRole('button', { name, exact: true }).first().click()
    },
    show: (text) => page.getByText(text, { exact: true }).first().waitFor(),
    fit: async () => {
      const dimensions = await page.evaluate(() =>
        [document.documentElement, ...document.querySelectorAll('dialog[open]')].map((el) => [
          el.scrollWidth,
          el.clientWidth,
        ]),
      )
      for (const [width, space] of dimensions)
        assert(width <= space + 1, page.url() + ' width ' + width + ' > ' + space)
    },
  }
}
