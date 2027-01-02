import assert from 'node:assert/strict'
import { inspect } from './browser.mjs'

// Seven findings across ten synthetic interviews. Price has eight distinct
// claims in four sessions by the end, overtaking findings with six sessions.
async function seed(page) {
  await page.evaluate(() => {
    const key = 'yonder-research-studio-v1'
    const ws = JSON.parse(localStorage.getItem(key))
    const template = ws.people.find((p) => p.topic === ws.current)
    const terms = ['地铁准点', '公交换车', '下雨', '听歌', '隐私', '价格', '清洁']
    const lines = ['01234', '01234', '0123', '0123', '012', '035', '236', '155', '0566', '005555']
    ws.people = lines.map((line, index) => ({
      ...template,
      id: 'field-' + index,
      name: '合成样本 ' + (index + 1),
      phase: '已完成',
      sample: index === 9 ? 3 : undefined,
      time: Date.now() - (lines.length - index) * 1000000,
      consent: true,
      rehearsal: Array.from(line, (digit, i) => ({
        id: 'text',
        question: '问题 ' + i,
        answer: terms[Number(digit)] + i,
        at: Date.now(),
      })),
    }))
    localStorage.setItem(key, JSON.stringify(ws))
  })
  await page.reload()
}

async function field(page) {
  await page.locator('.pigments[data-pigment=ready]').waitFor()
  return page.evaluate(() => {
    const spots = [...document.querySelectorAll('.pigments .spot')]
    const labels = [...document.querySelectorAll('.field-label')]
    return labels.map((label, i) => {
      const style = spots[i].style
      const hit = label.parentElement.querySelector('.spot-hit')
      const outline = document.createElement('div').style
      outline.clipPath = style.getPropertyValue('--outline')
      return {
        label: label.querySelector('span').textContent,
        mark: style.getPropertyValue('--tone') + spots[i].dataset.shape,
        x: style.left,
        y: style.top,
        matched: outline.clipPath === hit?.style.clipPath && hit.style.left === label.style.left,
      }
    })
  })
}

export async function checkField(browser, url, issues, out) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 930 } })
  const { click, fit } = inspect(page, issues)
  await page.goto(url)
  await page.locator('.pigments[data-pigment=ready]').waitFor()
  const dots = () =>
    page.locator('.spot-hit i').evaluateAll((els) => els.map((el) => getComputedStyle(el).opacity))
  const demo = await field(page)
  assert.equal(new Set(demo.map((f) => f.mark.slice(7))).size, 4)
  assert.deepEqual(await dots(), ['0', '0', '0', '0'])
  await page.locator('.spot-hit').first().hover()
  await page.waitForTimeout(500)
  assert.deepEqual(await dots(), ['1', '0', '0', '0'])
  assert.equal(await page.locator('.connections [data-flow]').count(), 3)
  assert.deepEqual(await page.locator('.field-label small').allTextContents(), ['同场 6', '同场 3', '同场 4'])
  await page.locator('.ink-figure').screenshot({ path: out + 'ink-hover.png' })
  await page.mouse.move(0, 0)
  await page.waitForTimeout(330)
  assert.deepEqual(await dots(), ['0', '0', '0', '0'])
  const help = page.getByRole('button', { name: '图形说明' })
  await help.hover()
  await page.getByRole('tooltip').waitFor()
  await page.locator('.ink-figure').screenshot({ path: out + 'ink-help.png' })
  await page.keyboard.press('Escape')
  await page.getByRole('tooltip').waitFor({ state: 'hidden' })
  await page.mouse.move(0, 0)

  await seed(page)
  const full = await field(page)
  assert.equal(full.length, 5)
  assert.equal(await page.locator('.spot-hit').count(), 5)
  assert(full.every((f) => f.matched))
  assert.deepEqual(await page.locator('.finding b').allTextContents(), [
    '时间把握',
    '价格与成本',
    '个人时间',
    '天气影响',
    '换乘负担',
  ])
  assert(full.some((f) => f.label === '价格与成本'))
  await page.waitForTimeout(850)
  await page.locator('.ink-figure').screenshot({ path: out + 'ink-five.png' })
  await click('下一页')
  assert.equal(await page.locator('.finding').count(), 2)
  assert.deepEqual(await field(page), full, 'paging the list must not replace the five leaders')
  await page.locator('.finding').first().click()
  await page.locator('dialog .citation').first().waitFor()
  await click('关闭')
  const range = page.getByLabel('按访谈时间回看')
  await range.press('Home')
  for (let i = 0; i < 5; i++) await range.press('ArrowRight')
  const early = await field(page)
  assert(early.some((f) => f.label === '隐私与授权'))
  assert(!early.some((f) => f.label === '价格与成本'))
  const seen = new Map([...early, ...full].map((f) => [f.label, f.mark]))
  assert.equal(seen.size, 6)
  assert.equal(new Set(seen.values()).size, 6)
  for (const survivor of early.filter((f) => f.label !== '隐私与授权')) {
    assert.deepEqual(
      full.find((f) => f.label === survivor.label),
      survivor,
    )
  }
  await page.waitForTimeout(800)
  await page.locator('.ink-figure').screenshot({ path: out + 'ink-five-early.png' })
  await range.press('End')
  assert.deepEqual(await field(page), full)
  await click('回到全部访谈')
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 })
    await fit()
    const rects = await page
      .locator('.field-label')
      .evaluateAll((els) => els.map((el) => el.getBoundingClientRect().toJSON()))
    for (const [i, a] of rects.entries()) {
      assert(a.left >= 0 && a.right <= width)
      for (const b of rects.slice(i + 1)) {
        assert(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top)
      }
    }
    await page.waitForTimeout(700)
    await page.locator('.ink-figure').screenshot({ path: out + 'ink-five-' + width + '.png' })
  }
  await page.close()
  console.log('Hover, shared counts, evidence ranking, replacement, rewind and five-label layout passed')
}
