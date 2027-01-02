import { createServer } from 'node:http'
import { pathToFileURL } from 'node:url'
import { providerBases, ttsModel, previewText } from '../src/register/providers.js'

// Before account creation there is no administrator token. These two read-only
// lookups use the 02 request/response fields, never its saved or system keys.
// Fixed destinations and no redirects keep arbitrary gateways out of this relay.
const modelsPath = '/api/register/llm/models'
const previewPath = '/api/register/voice/preview'
const voicesPath = '/api/register/voice/voices'

async function models(base, key, query) {
  const headers =
    base === providerBases.anthropic
      ? { 'x-api-key': key, 'anthropic-version': '2023-06-01' }
      : { Authorization: 'Bearer ' + key }
  const body = await query(base + '/models', { headers })
  const items = body.data ?? body.output?.models
  const ids = items.map((row) => row.id || row.model).filter((id) => typeof id === 'string')
  return { models: [...new Set(ids)].sort() }
}

async function voices(key, query) {
  const url = 'https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization'
  const voices = new Map()
  const size = 100
  for (let page = 0; page < 10; page++) {
    const data = await query(url, {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        model: 'voice-enrollment',
        input: { action: 'list_voice', page_index: page, page_size: size },
      }),
    })
    const rows = data.output?.voice_list ?? data.output?.voices ?? data.voices
    if (!Array.isArray(rows)) throw Error()
    for (const row of rows) {
      const id = row.voice_id || row.id
      if (!id || (row.status && row.status !== 'OK')) continue
      if (row.target_model ? row.target_model !== ttsModel : !id.startsWith(ttsModel + '-')) continue
      const hint = row.voice_prompt?.trim().slice(0, 16)
      const name = row.name || row.voice_name || (hint ? hint + ' · ' + id.slice(-6) : id)
      voices.set(id, { id, name, type: 'custom' })
    }
    if (rows.length < size) break
  }
  return { voices: [...voices.values()] }
}

export function registrationApi(upstream = fetch) {
  return async (req, res, next) => {
    const preview = req.url === previewPath
    if (!preview && req.url !== modelsPath && req.url !== voicesPath) return next()
    function reply(status, data = {}) {
      res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
      res.end(JSON.stringify(data))
    }
    if (req.method !== 'POST') return reply(405)
    if (req.headers['sec-fetch-site'] === 'cross-site') return reply(403)
    if (req.headers['content-type']?.split(';')[0] !== 'application/json') return reply(415)
    let input
    try {
      let content = ''
      req.setEncoding('utf8')
      for await (const part of req) {
        content += part
        if (content.length > 8192) return reply(413)
      }
      input = JSON.parse(content)
    } catch {
      return reply(400)
    }
    const llm = req.url === modelsPath
    const key = llm ? input?.api_key : input?.dashscope_api_key
    if (typeof key !== 'string' || !key || /\s|\*|\.\.\./.test(key) || key === 'yonder-demo-only')
      return reply(400)
    if (llm && !Object.values(providerBases).includes(input.base_url)) return reply(400)
    if (!llm && input.tts_model && input.tts_model !== ttsModel) return reply(400)
    const cancel = new AbortController()
    res.once('close', () => cancel.abort())
    const signal = AbortSignal.any([cancel.signal, AbortSignal.timeout(15000)])
    const query = async (url, options) => {
      const response = await upstream(url, { ...options, redirect: 'error', signal })
      if (!response.ok) throw response.status
      return response.json()
    }
    try {
      if (preview) {
        const voice = input.voice_id
        if (typeof voice !== 'string' || !voice.startsWith(ttsModel + '-') || !/^[a-zA-Z0-9._-]{1,256}$/.test(voice))
          return reply(400)
        const response = await upstream('https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer', {
          method: 'POST',
          headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json', 'X-DashScope-SSE': 'enable' },
          redirect: 'error',
          signal,
          body: JSON.stringify({ model: ttsModel, input: { text: previewText, voice, format: 'mp3' } }),
        })
        if (!response.ok) throw response.status
        const chunks = []
        for (const line of (await response.text()).split('\n')) {
          if (!line.startsWith('data:')) continue
          const payload = line.slice(5).trim()
          if (!payload || payload === '[DONE]') continue
          const event = JSON.parse(payload)
          if (event.code) throw Error()
          if (event.output?.type === 'sentence-synthesis' && event.output.audio?.data)
            chunks.push(Buffer.from(event.output.audio.data, 'base64'))
        }
        if (!chunks.length) throw Error()
        res.writeHead(200, { 'Content-Type': 'audio/mpeg', 'Cache-Control': 'no-store' })
        return res.end(Buffer.concat(chunks))
      }
      const list = llm ? await models(input.base_url, key, query) : await voices(key, query)
      reply(200, list)
    } catch (status) {
      // Provider exceptions can contain credentials. Do not forward or log them.
      reply([400, 401, 403, 429].includes(status) ? status : 502)
    }
  }
}

export function registrationApiPlugin() {
  const install = (server) => {
    server.middlewares.use(registrationApi())
  }
  return { name: 'registration-api', configureServer: install, configurePreviewServer: install }
}

// Optional same-origin upstream for a static deployment. Route only
// /api/register/ here, keeping /api/admin/ on 02.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const handler = registrationApi()
  const server = createServer((req, res) =>
    handler(req, res, () => {
      res.writeHead(404)
      res.end()
    }),
  )
  server.listen(Number(process.env.PORT || 5197), '127.0.0.1', () => {
    console.log('Registration catalog listening on 127.0.0.1:' + server.address().port)
  })
}
