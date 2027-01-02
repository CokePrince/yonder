// Run against the platform build. Replace only outbound calls to providers;
// the anonymous registration middleware and field selection are real.
import assert from 'node:assert/strict'
import { preview } from 'vite'
import { launch, inspect } from './browser.mjs'
import { registrationApi } from '../tools/registration-api.mjs'

const requested = []
const gate = Promise.withResolvers()
const stale = Promise.withResolvers()
async function provider(url, options) {
  const { headers, body, redirect } = options
  assert.equal(redirect, 'error')
  requested.push({ url, headers, body })
  if (headers.Authorization === 'Bearer expired-request') {
    stale.resolve()
    await gate.promise
    return Response.json({ data: [{ id: 'stale-model' }] })
  }
  if (url.endsWith('/SpeechSynthesizer')) {
    const audio = Buffer.alloc(44 + 32000)
    audio.write('RIFF')
    audio.writeUInt32LE(audio.length - 8, 4)
    audio.write('WAVEfmt ', 8)
    ;[16, 65537, 8000, 16000, 1048578].forEach((n, i) => audio.writeUInt32LE(n, 16 + i * 4))
    audio.write('data', 36)
    audio.writeUInt32LE(audio.length - 44, 40)
    return new Response([audio.subarray(0, 43), audio.subarray(43)].map(part =>
      'data:' + JSON.stringify({ output: { type: 'sentence-synthesis', audio: { data: part.toString('base64') } } })
    ).join('\n\n'))
  }
  if (url.endsWith('/models'))
    return Response.json({ data: [{ id: 'sample-2' }, { id: 'sample-1' }, { id: 'sample-1' }] })
  return Response.json({
    output: {
      voice_list: [
        { voice_id: 'cosyvoice-v3.5-flash-vd-a123456789', name: '晨声', status: 'OK' },
        { voice_id: 'cosyvoice-v3.5-flash-vd-b123abc987', name: '溪声', status: 'OK' },
        { voice_id: 'cosyvoice-v3.5-plus-vd-c', name: '其他模型', status: 'OK' },
        { voice_id: 'cosyvoice-v3.5-flash-vd-d', name: '未就绪', status: 'DEPLOYING' },
      ],
    },
  })
}
const server = await preview({
  mode: 'platform',
  build: { outDir: 'dist/platform' },
  preview: { host: '127.0.0.1', port: 0, open: false },
  plugins: [
    {
      name: 'fixture-providers',
      enforce: 'pre',
      configurePreviewServer(server) {
        server.middlewares.use(registrationApi(provider))
      },
    },
  ],
})
const origin = server.resolvedUrls.local[0]
const browser = await launch()
try {
  for (const body of [
    { base_url: 'https://unconfigured.example', api_key: 'unused' },
    { base_url: 'https://api.deepseek.com', api_key: '' },
    { base_url: 'https://api.deepseek.com', api_key: '***' },
  ]) {
    const response = await fetch(origin + 'api/register/llm/models', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    })
    assert.equal(response.status, 400)
  }
  assert.equal(requested.length, 0)
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 }, reducedMotion: 'reduce' })
  const issues = []
  const { fit } = inspect(page, issues)
  const action = (name) => page.getByRole('button', { name, exact: true }).click()
  const field = (name) => page.getByLabel(name, { exact: true })
  const select = async (name, option) => {
    const tag = page.getByRole('group', { name, exact: true }).getByRole('button', { name: option, exact: true })
    await tag.click()
    assert.equal(await tag.getAttribute('aria-pressed'), 'true')
  }
  const advance = () => page.locator('.advance .btn').click()
  const traffic = []
  let frames = 0
  page.on('request', (r) => {
    if (r.url().includes('/api/')) traffic.push({ path: new URL(r.url()).pathname, body: r.postDataJSON() })
    if (/participant-.*\.html/.test(r.url())) frames++
  })
  await page.goto(origin)
  await page.getByRole('link', { name: '注册账号' }).click()
  await action('填入示例')
  await page.getByRole('checkbox').check()
  await advance()
  await advance()
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await action('配置教程')
  await page.locator('.api-guide').getByText(/登录 DeepSeek/).waitFor()
  await field('API Key').fill('expired-request')
  assert.equal(requested.length, 0)
  await action('确认')
  await Promise.race([
    stale.promise,
    new Promise((_, reject) => setTimeout(() => reject(Error('No upstream model request')), 5000).unref()),
  ])
  assert.equal(await page.locator('.load-options svg').evaluate(el => getComputedStyle(el).animationName), 'catalog-spin')
  await field('API Key').fill('model-query')
  gate.resolve()
  await action('确认')
  await select('模型', 'sample-2')
  assert.equal(await page.locator('.load-options path').evaluate(el => getComputedStyle(el).animationName), 'catalog-check')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await action('继续配置百炼语音 →')
  await page.getByRole('link', { name: '登录百炼' }).waitFor()
  const checkImage = async (name) => {
    await action(name)
    const img = page.getByRole('dialog').locator('img')
    await img.evaluate(el => el.decode())
    assert(await img.isVisible())
    await page.getByRole('dialog').screenshot({ path: 'test-results/' + await img.getAttribute('class') + '.png' })
    await page.keyboard.press('Escape')
  }
  await checkImage('创建 API Key')
  await page.locator('.service-form').screenshot({ path: 'test-results/guide-voice.png' })
  await field('百炼 API Key').fill('voice-query')
  await action('确认')
  await select('音色', 'abc987')
  await page.locator('.api-guide').getByText(/两项已完成/).waitFor()
  await checkImage('「资产」条目右侧 ID')
  await checkImage('选择 cosyvoice-v3.5-flash')
  await action('收起教程')
  await page.getByText(/百炼将按 API 用量计费/).waitFor()
  assert.equal(await page.locator('.catalog-choice button[aria-pressed]').count(), 2)
  assert.equal(frames, 0)
  assert.deepEqual(traffic, [
    {
      path: '/api/register/llm/models',
      body: { base_url: 'https://api.deepseek.com', api_key: 'expired-request' },
    },
    {
      path: '/api/register/llm/models',
      body: { base_url: 'https://api.deepseek.com', api_key: 'model-query' },
    },
    {
      path: '/api/register/voice/voices',
      body: { dashscope_api_key: 'voice-query', tts_model: 'cosyvoice-v3.5-flash' },
    },
  ])
  assert.equal(requested.length, 3)
  assert.equal(requested[1].url, 'https://api.deepseek.com/models')
  assert.equal(requested[1].headers.Authorization, 'Bearer model-query')
  assert.equal(requested[2].url, 'https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization')
  assert.equal(JSON.parse(requested[2].body).input.action, 'list_voice')
  assert.equal(requested[2].headers.Authorization, 'Bearer voice-query')
  await page.evaluate(() => {
    const play = HTMLMediaElement.prototype.play
    HTMLMediaElement.prototype.play = function () {
      this.addEventListener('playing', () => { window.previewStarted = true })
      return play.call(this)
    }
  })
  await action('试听 456789')
  await page.waitForFunction(() => window.previewStarted)
  assert.equal(JSON.parse(requested.at(-1).body).input.voice, 'cosyvoice-v3.5-flash-vd-a123456789')
  await action('停止试听 456789')
  await page.getByRole('button', { name: 'abc987', pressed: true }).waitFor()
  await advance()
  const frame = page.frameLocator('iframe')
  await frame.locator('.vivid-btn-auth').waitFor()
  await field('派发者姓名').fill('王伟')
  await frame.getByText('王伟').waitFor()
  await fit()
  assert.equal(frames, 1)
  await action('上一步')
  await page.getByText('sample-2', { exact: true }).waitFor()
  await page.getByRole('radio', { name: '百炼语音' }).check()
  await page.getByText('abc987', { exact: true }).waitFor()
  await advance()
  await advance()
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0)
  await page.getByRole('link', { name: '返回平台登录' }).click()
  await page.getByRole('button', { name: '登录' }).waitFor()
  assert.equal(traffic.length, 4)
  assert.deepEqual(issues, [])
  // Older 02 versions return a platform-specific voice only when the cloud
  // responds with voice_list. Never pass the login token to the fallback.
  await page.evaluate(() => sessionStorage.setItem('yonder-platform-token', 'isolated-admin'))
  let adminQueries = 0
  await page.route('**/api/admin/voice/voices', async (route) => {
    const req = route.request()
    assert.equal(req.headers().authorization, 'Bearer isolated-admin')
    assert.equal(req.postDataJSON().dashscope_api_key, 'personal-voice')
    adminQueries++
    await route.fulfill({ json: { voices: [{ type: 'system', name: '平台音色', id: 'platform-only' }] } })
  })
  const sent = []
  page.on('request', (r) => {
    if (r.url().endsWith('/api/register/voice/voices')) sent.push(r.headers().authorization)
  })
  await page.goto(origin + 'register.html')
  await action('填入示例')
  await page.getByRole('checkbox').check()
  await advance()
  await advance()
  await page.getByRole('radio', { name: '百炼语音' }).check()
  await field('百炼 API Key').fill('personal-voice')
  await action('确认')
  await select('音色', '456789')
  assert.equal(adminQueries, 1)
  assert.deepEqual(sent, [undefined])
  assert.equal(requested.at(-1).headers.Authorization, 'Bearer personal-voice')
  assert.deepEqual(issues, [])
  console.log(
    'Platform entry, anonymous lookups, signed-in fallback, stale data, selection and preview passed.',
  )
} finally {
  gate.resolve()
  await browser.close()
  await new Promise((resolve) => server.httpServer.close(resolve))
}
