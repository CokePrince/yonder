import { token } from '../platform'
import { providerBases, ttsModel } from './providers.js'

export const voiceDesign =
  'https://bailian.console.aliyun.com/cn-beijing/model/experience/voice/sound-design?model=' + ttsModel
export const voiceModel = 'CosyVoice v3.5 Flash'

export const providers: Record<string, { name: string; console: string; base: string }> = {
  deepseek: {
    name: 'DeepSeek',
    console: 'https://platform.deepseek.com/api_keys',
    base: providerBases.deepseek,
  },
  qwen: {
    name: '阿里云百炼',
    console: 'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',
    base: providerBases.qwen,
  },
  openai: {
    name: 'OpenAI',
    console: 'https://platform.openai.com/api-keys',
    base: providerBases.openai,
  },
  anthropic: {
    name: 'Anthropic',
    console: 'https://console.anthropic.com/settings/keys',
    base: providerBases.anthropic,
  },
  custom: { name: '自定义兼容接口', console: '', base: '' },
}

export type Kind = 'llm' | 'voice'
interface Option {
  id: string
  name: string
}
export interface Service {
  provider: string
  base: string
  key: string
  selection: string
  confirmed?: boolean
  manual?: boolean
  options: Option[]
}
export type Config = Record<Kind, Service>
export function emptyService(provider: string): Service {
  return { provider, base: providers[provider].base, key: '', selection: '', options: [] }
}
export const emptyConfig: Config = { llm: emptyService('deepseek'), voice: emptyService('qwen') }

export function validate(kind: Kind, data: Service, forLookup = false) {
  if (kind === 'llm' && data.provider === 'custom') {
    try {
      const u = new URL(data.base)
      const local = ['127.0.0.1', 'localhost', '[::1]'].includes(u.hostname) && u.protocol === 'http:'
      if ((u.protocol !== 'https:' && !local) || u.username || u.password || u.search || u.hash) throw Error()
    } catch {
      return '请填写有效的 HTTPS 接口地址或本机地址'
    }
  }
  if (!data.key.trim() || /\s|\*|\.\.\.|…|•/.test(data.key.trim()))
    return kind === 'llm' ? '请填写有效的 API Key' : '请填写有效的百炼 API Key'
  if (!forLookup && !data.selection.trim())
    return kind === 'llm' ? '请点击确认拉取模型' : '请点击确认拉取音色'
  return ''
}

interface Catalog {
  models?: string[]
  voices?: (Option & { type?: string })[]
  data?: { id: string }[]
}

// Keep credentials out of URLs, persistent storage, and the participant frame.
// An explicit lookup queries one provider only. Never use stored provider keys.
export async function getCatalog(kind: Kind, data: Service, signal: AbortSignal) {
  const key = data.key.trim()
  const llm = kind === 'llm'
  const admin = data.provider !== 'anthropic' ? token() : ''
  const direct = !admin && data.provider === 'custom'
  const path = llm ? 'llm/models' : 'voice/voices'
  const base = data.base.trim().replace(/\/+$/, '')
  const body = llm ? { base_url: base, api_key: key } : { dashscope_api_key: key, tts_model: ttsModel }
  async function query(admin: string) {
    const headers = new Headers()
    if (!direct) headers.set('Content-Type', 'application/json')
    if (admin || direct) headers.set('Authorization', 'Bearer ' + (admin || key))
    const endpoint = direct ? base + '/models' : (admin ? '/api/admin/' : '/api/register/') + path
    const response = await fetch(endpoint, {
      method: direct ? 'GET' : 'POST',
      headers,
      body: direct ? undefined : JSON.stringify(body),
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      referrerPolicy: 'no-referrer',
      signal: AbortSignal.any([signal, AbortSignal.timeout(18000)]),
    }).catch(() => {
      throw Error(
        direct ? '请检查接口地址和跨域访问设置，或手动填写模型 ID。' : '拉取超时或网络不可用，请重试。',
      )
    })
    if (!response.ok) {
      if (response.status === 404 || response.status === 405)
        throw Error('当前服务未接入列表查询，请手动填写 ID。')
      if (response.status === 429) throw Error('请求频繁，请稍后重试。')
      if (response.status === 401 && admin) throw Error('平台登录已过期，请重新登录。')
      throw Error('无法拉取，请核对密钥和服务权限。')
    }
    const result: Catalog | null = await response.json().catch(() => null)
    if (!result) throw Error('未收到列表，请检查服务配置。')
    return result
  }
  let result = await query(admin)
  // 02 also returns its own voice when it can't parse a provider's voice_list.
  // That account-specific ID may not belong to the key entered here. In this
  // case query the registration adapter without passing a platform token.
  if (admin && !llm && result.voices?.every((item) => item.type === 'system')) {
    result = await query('')
  }
  const rows = llm
    ? (direct ? result.data : result.models?.map((id) => ({ id })))?.map(({ id }) => ({ id, name: id }))
    : result.voices
  if (!Array.isArray(rows)) throw Error('列表返回格式异常，请重试。')
  const unique = new Map<string, Option>()
  for (const item of rows) {
    if (typeof item?.id !== 'string' || !item.id.trim()) continue
    if (!llm && /^cosyvoice-/i.test(item.id) && !item.id.startsWith(ttsModel + '-')) continue
    unique.set(item.id, { id: item.id, name: item.name || item.id })
  }
  return [...unique.values()]
}
