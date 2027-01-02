import { useEffect, useRef, useState } from 'react'
import {
  ArrowUpRight,
  BookOpen,
  Building2,
  Check,
  ChevronRight,
  Eye,
  EyeOff,
  KeyRound,
  LoaderCircle,
  LogOut,
  Mail,
  MessageCircleQuestion,
  Mic2,
  Plus,
  Square,
  UserRound,
  Volume2,
  X,
} from 'lucide-react'
import guideImage from './shared/bailian-guide.png'
import { palette, loadBrand } from './shared/brand'
import { providers, voiceDesign, voiceModel, type Kind } from './shared/catalog'
import { Field, Modal, ripple, Segment, Toggle } from './shared/Controls'
import { Frame } from './shared/Preview'
import { Choice } from './ui/Choice'
import { Empty, PageHead, Sheet } from './ui/common'
import { api, logout, useAction } from './platform'
import { useStudio } from './state'
import './shared/fields.css'
import './shared/customize.css'
import './settings.css'

export function Settings() {
  const { data, open } = useStudio()
  const links = [
    {
      name: '个人信息与知情页',
      hint: '姓名、机构、职务、头像与机构标识',
      Icon: UserRound,
      view: <Profile />,
    },
    { name: '模型与语音', hint: 'API 配置教程、模型及访谈助手音色', Icon: Mic2, view: <Config /> },
    { name: '修改密码', hint: '更新当前账号的登录密码', Icon: KeyRound, view: <Password /> },
    { name: '问题与反馈', hint: '提交工单或邮件联系我们', Icon: MessageCircleQuestion, view: <Feedback /> },
  ]
  return (
    <>
      <PageHead title="设置" topic={false}>
        <div className="account-id">
          <b>{data.user.name}</b>
          <small>{data.user.org || '个人工作区'}</small>
        </div>
      </PageHead>
      {links.map(({ name, hint, Icon, view }) => (
        <button key={name} className="setting-row" onClick={() => open(view)}>
          <Icon />
          <div>
            <h3>{name}</h3>
            <p>{hint}</p>
          </div>
          <ChevronRight />
        </button>
      ))}
      <button className="quiet danger leave" onClick={logout}>
        <LogOut />
        退出登录
      </button>
    </>
  )
}

function Visibility({
  checked,
  label,
  onChange,
}: {
  checked: boolean
  label: string
  onChange: (visible: boolean) => void
}) {
  const [revision, replay] = useState(0)
  useEffect(() => {
    if (!revision) return
    const timer = window.setTimeout(() => replay(0), 1500)
    return () => clearTimeout(timer)
  }, [revision])

  return (
    <button
      type="button"
      className="icon visibility"
      role="switch"
      aria-label={label}
      aria-checked={checked}
      title={checked ? '点击对受访者隐藏' : '点击对受访者展示'}
      onClick={() => {
        onChange(!checked)
        replay((n) => n + 1)
      }}
    >
      {checked ? <Eye size={19} /> : <EyeOff size={19} />}
      <span aria-hidden="true">{revision ? (checked ? '对受访者展示' : '对受访者隐藏') : ''}</span>
    </button>
  )
}

function Profile() {
  const { data, set, close, toast } = useStudio()
  const [user, edit] = useState(data.user)
  const [logoColor, setLogoColor] = useState('')
  const [submitted, tried] = useState(false)
  const theme = (user.color || '#007b70').toLowerCase()
  const [voiceAvailable, setVoiceAvailable] = useState(false)
  useEffect(() => {
    const ctl = new AbortController()
    void api<{ has_effective_dashscope: boolean }>('settings/api-config', 'GET', undefined, ctl.signal)
      .then((config) => setVoiceAvailable(config.has_effective_dashscope))
      .catch(() => {})
    return () => ctl.abort()
  }, [])
  const { busy, error, run } = useAction()
  const colors =
    logoColor && !palette.some(([, hex]) => hex === logoColor)
      ? [['标识取色', logoColor] as const, ...palette]
      : palette
  const chosen = colors.find(([, hex]) => hex === theme)?.[0] || '自定义色'

  const image = (field: 'avatar' | 'logo', f?: File) =>
    run(async () => {
      if (!f) return
      const { image: src, color } = await loadBrand(f, field === 'logo')
      if (field === 'logo' && color) setLogoColor(color)
      edit((current) => ({ ...current, [field]: src, color: color || current.color }))
    })
  const save = () =>
    run(async () => {
      tried(true)
      if (!user.name.trim()) throw Error('请填写派发者姓名')
      await api('profile', 'PUT', {
        display_name: user.name,
        show_in_consent: user.showName,
        organization: user.org,
        title: user.job,
        show_org_in_consent: user.showOrg,
        show_title_in_consent: user.showJob,
        theme_primary: user.color,
        consent_branding: {
          avatar_image: user.avatar !== data.user.avatar ? user.avatar : undefined,
          organization_logo: user.logo !== data.user.logo ? user.logo : undefined,
          use_logo_watermark: !!user.logo && user.watermark,
        },
      })
      set((w) => ({
        ...w,
        user: { ...user, name: user.name.trim(), org: user.org.trim(), job: user.job.trim() },
      }))
      close()
      toast('个人信息已保存')
    })

  return (
    <Sheet title="个人信息与知情页" size="wide personal-settings">
      <form
        className="form settings-reg"
        noValidate
        onPointerDown={ripple}
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <div className="personal-grid">
          <div className="profile-column">
            <section className="profile-card">
              <header className="profile-card-head">
                <div>
                  <h3>研究者名片</h3>
                  <small>点击右侧眼睛图标可控制是否向受访者展示机构与职务</small>
                </div>
              </header>
              <div className="reg-fields">
                <Field
                  label="派发者姓名"
                  value={user.name}
                  required
                  maxLength={60}
                  error={submitted && !user.name.trim() ? '请填写派发者姓名' : ''}
                  onChange={(name) => edit({ ...user, name })}
                />
                <div className="issuer-details">
                  <Field
                    label="机构"
                    value={user.org}
                    maxLength={100}
                    onChange={(org) => edit({ ...user, org })}
                    trailing={
                      <Visibility
                        label="显示机构"
                        checked={user.showOrg}
                        onChange={(showOrg) => edit({ ...user, showOrg })}
                      />
                    }
                  />
                  <Field
                    label="职务"
                    value={user.job}
                    maxLength={60}
                    onChange={(job) => edit({ ...user, job })}
                    trailing={
                      <Visibility
                        label="显示职务"
                        checked={user.showJob}
                        onChange={(showJob) => edit({ ...user, showJob })}
                      />
                    }
                  />
                </div>
              </div>
            </section>

            <section className="profile-card">
              <header className="profile-card-head">
                <div>
                  <h3>邀约页视觉</h3>
                  <small>头像、机构标识与主题色会同步呈现在受访者知情页</small>
                </div>
                <span className="theme-chip">
                  <i style={{ backgroundColor: theme }} />
                  {chosen}
                </span>
              </header>

              <div className="brand-cards">
                {(['avatar', 'logo'] as const).map((field) => {
                  const isAvatar = field === 'avatar'
                  const label = isAvatar ? '个人头像' : '机构标识'
                  const note = isAvatar ? '显示在邀约页顶部' : '上传后自动取色'
                  return (
                    <div className="brand-card" key={field}>
                      <label className="upload">
                        <span className={isAvatar ? 'brand-thumb is-avatar' : 'brand-thumb is-logo'}>
                          {user[field] ? (
                            <img src={user[field]} alt="" />
                          ) : isAvatar ? (
                            <UserRound />
                          ) : (
                            <Building2 />
                          )}
                          {!user[field] && <Plus size={14} />}
                        </span>
                        <div className="brand-copy">
                          <b>{label}</b>
                          <small>{user[field] ? '点击更换图片' : note}</small>
                        </div>
                        <input
                          type="file"
                          aria-label={label}
                          accept="image/jpeg,image/png,image/webp"
                          disabled={busy}
                          onChange={(e) => {
                            void image(field, e.target.files?.[0])
                            e.target.value = ''
                          }}
                        />
                      </label>
                      {user[field] && (
                        <button
                          type="button"
                          className="brand-clear"
                          disabled={busy}
                          aria-label={'移除' + label}
                          onClick={() => {
                            if (field === 'logo') setLogoColor('')
                            edit({
                              ...user,
                              [field]: '',
                              watermark: field === 'logo' ? false : user.watermark,
                            })
                          }}
                        >
                          <X size={14} />
                        </button>
                      )}
                    </div>
                  )
                })}
              </div>

              <div className="profile-palette-block">
                <div className="profile-palette-head">
                  <b>主题色</b>
                  <div className="custom-tone">
                    <span style={{ background: theme }}>
                      <input
                        type="color"
                        aria-label="自定义主题色"
                        value={theme}
                        onChange={(e) => edit({ ...user, color: e.target.value })}
                      />
                    </span>
                    <input
                      key={theme}
                      aria-label="主题色十六进制值"
                      defaultValue={theme.toUpperCase()}
                      maxLength={7}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault()
                          e.currentTarget.blur()
                        }
                      }}
                      onBlur={(e) => {
                        const hex = e.target.value.trim().replace(/^#/, '')
                        if (/^[0-9a-f]{6}$/i.test(hex)) edit({ ...user, color: '#' + hex.toLowerCase() })
                        else e.target.value = theme.toUpperCase()
                      }}
                    />
                  </div>
                </div>
                <div className="reg-colors" role="group" aria-label="选择主题色">
                  {colors.map(([label, hex]) => (
                    <button
                      type="button"
                      key={hex}
                      style={{ backgroundColor: hex }}
                      aria-label={label}
                      title={label}
                      aria-pressed={hex === theme}
                      onClick={() => edit({ ...user, color: hex })}
                    >
                      <Check size={15} />
                    </button>
                  ))}
                </div>
              </div>

              <div className="profile-watermark-row">
                <Toggle
                  checked={!!user.logo && !!user.watermark}
                  disabled={!user.logo}
                  onChange={(watermark) => edit({ ...user, watermark })}
                >
                  用机构标识替换山水背景{!user.logo ? '（需先上传机构标识）' : ''}
                </Toggle>
              </div>
            </section>
          </div>

          <aside className="identity-preview">
            <small>
              <i className="dot" />
              实时预览 · 受访者邀约页
            </small>
            <Frame
              title="受访者邀约页"
              close={close}
              view={{
                profile: {
                  name: user.name,
                  organization: user.org,
                  title: user.job,
                  show_org_in_consent: user.showOrg,
                  show_title_in_consent: user.showJob,
                  avatar_image: user.avatar || '',
                  organization_logo: user.logo || '',
                  theme_primary: user.color || '#007b70',
                  logoColor,
                  use_logo_watermark: !!user.logo && !!user.watermark,
                },
                voiceAvailable,
              }}
            />
          </aside>
        </div>
        {error && <p role="alert">{error}</p>}
        <footer className="actions">
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn ripple" disabled={busy}>
            保存设置
          </button>
        </footer>
      </form>
    </Sheet>
  )
}

const sourceLabel = (status: string) =>
  status === 'personal' ? '自备 API' : status === 'system' ? '平台提供' : '未配置'

function detectProvider(baseUrl: string): string {
  const clean = baseUrl.trim().replace(/\/+$/, '').toLowerCase()
  if (!clean) return 'deepseek'
  for (const [key, item] of Object.entries(providers)) {
    if (key === 'custom') continue
    if (item.base && clean === item.base.replace(/\/+$/, '').toLowerCase()) return key
  }
  return 'custom'
}

function SettingsApiGuide({
  kind,
  providerKey,
  hasKey,
  hasSavedKey,
  status,
  busy,
  hasOptions,
  hasSelection,
  onSwitchKind,
}: {
  kind: Kind
  providerKey: string
  hasKey: boolean
  hasSavedKey: boolean
  status: string
  busy: boolean
  hasOptions: boolean
  hasSelection: boolean
  onSwitchKind: () => void
}) {
  const voice = kind === 'voice'
  const provider = providers[providerKey] || providers.deepseek
  const docs = voice
    ? 'https://help.aliyun.com/zh/model-studio/get-api-key'
    : providerKey === 'qwen'
      ? 'https://help.aliyun.com/zh/model-studio/get-api-key'
      : 'https://api-docs.deepseek.com/zh-cn/'
  const figures = {
    key: '在「按量付费」右侧创建 API Key',
    design: '选择 cosyvoice-v3.5-flash 和「音色设计」',
    asset: '打开「资产」，查看条目右侧 ID 的末 6 位',
  }
  const [figure, show] = useState<keyof typeof figures | null>(null)
  const picture = (id: keyof typeof figures, label: string) => (
    <button type="button" className="guide-picture" aria-haspopup="dialog" onClick={() => show(id)}>
      {label}
    </button>
  )

  const step = busy
    ? '正在查询'
    : hasOptions
      ? voice
        ? '选择并试听音色'
        : '选择语言模型'
      : hasKey
        ? '点击确认拉取列表'
        : hasSavedKey
          ? '已配置，可刷新或更换'
          : '获取并粘贴密钥'

  const createVoice = (
    <>
      点此
      <a href={voiceDesign} target="_blank" rel="noopener noreferrer">
        创建音色
      </a>
      ，{picture('design', '选择 cosyvoice-v3.5-flash')}，输入声音描述并生成。完成后再点「确认」刷新。
    </>
  )

  let hint
  if (busy) {
    hint = '请稍候，查询结果会显示在「确认」右侧。'
  } else if (hasOptions) {
    hint = voice ? (
      <>
        音色短码对应百炼「音色设计」中{picture('asset', '「资产」条目右侧 ID')} 的末 6 位。点击喇叭试听，点击短码选用音色。
        {createVoice}
      </>
    ) : (
      '高亮标签是当前选择，点击其他标签即可切换；结果中如有 deepseek-flash，可优先选择它。'
    )
  } else if (!hasKey && hasSavedKey) {
    hint = voice ? (
      <>
        当前已生效（{sourceLabel(status)}）。密钥留空将沿用已保存配置；可直接点击「确认」拉取可用音色，或粘贴新的百炼 API Key 替换。
        {createVoice}
      </>
    ) : (
      <>
        当前已生效（{sourceLabel(status)}）。密钥留空将沿用已保存配置；可直接点击「确认」拉取可用模型，或粘贴新密钥替换。自备 API 时需同时配置语言模型与语音模型密钥。
      </>
    )
  } else if (!hasKey) {
    hint = (
      <>
        点此
        <a href={provider.console || providers.deepseek.console} target="_blank" rel="noopener noreferrer">
          {voice ? '登录阿里云百炼' : `登录 ${provider.name} 控制台`}
        </a>
        ，{voice ? picture('key', '创建 API Key') : '在 API Keys 页面创建密钥'}，复制完整密钥并粘贴到输入框，然后点击「确认」。
      </>
    )
  } else {
    hint = voice
      ? '已输入新密钥，点击「确认」查询已有音色。没有音色时，可在查询后前往百炼创建。'
      : '已输入新密钥，点击「确认」查看可用模型，或直接在下方填写模型 ID。'
  }

  return (
    <aside className="api-guide" aria-label="API 配置教程">
      <div className="line">
        <b>
          {voice ? '阿里云百炼语音' : provider.name} · {step}
        </b>
        <a href={docs} target="_blank" rel="noopener noreferrer">
          官方指南 <ArrowUpRight />
        </a>
      </div>
      <p aria-live="polite">{hint}</p>
      {hasSelection && !busy && (
        <button type="button" onClick={onSwitchKind}>
          {voice ? '切换配置语言模型' : '继续配置语音模型'} →
        </button>
      )}
      {figure && (
        <Modal title={figures[figure]} close={() => show(null)}>
          <img className={'guide-image guide-' + figure} src={guideImage} alt={figures[figure]} />
        </Modal>
      )}
    </aside>
  )
}

function AdminVoiceTags({
  voices,
  selected,
  dashscopeKey,
  onSelect,
}: {
  voices: { id: string; name: string }[]
  selected: string
  dashscopeKey: string
  onSelect: (id: string) => void
}) {
  const [playing, setPlaying] = useState('')
  const [previewError, setPreviewError] = useState('')
  const active = useRef<AbortController | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const clips = useRef(new Map<string, string>())

  useEffect(
    () => () => {
      active.current?.abort()
      audioRef.current?.pause()
    },
    [],
  )

  async function listen(id: string) {
    active.current?.abort()
    audioRef.current?.pause()
    setPreviewError('')
    if (playing === id) {
      setPlaying('')
      return
    }
    const ctl = new AbortController()
    active.current = ctl
    setPlaying(id)
    try {
      let src = clips.current.get(id + '|' + dashscopeKey.trim())
      if (!src) {
        const res = await api<{ audio_base64: string; format: string }>(
          'voice/preview',
          'POST',
          { dashscope_api_key: dashscopeKey.trim() || undefined, voice: id },
          ctl.signal,
        )
        src = 'data:audio/' + (res.format || 'wav') + ';base64,' + res.audio_base64
        clips.current.set(id + '|' + dashscopeKey.trim(), src)
      }
      if (ctl.signal.aborted) return
      const audio = new Audio(src)
      audioRef.current = audio
      audio.onended = () => setPlaying('')
      audio.onerror = () => {
        setPlaying('')
        setPreviewError('试听播放失败，请检查音色权限后重试')
      }
      await audio.play()
    } catch (e) {
      if (!ctl.signal.aborted) {
        setPlaying('')
        setPreviewError(e instanceof Error ? e.message : '试听失败，请检查百炼密钥或音色权限')
      }
    }
  }

  return (
    <>
      {voices.map(({ id, name }) => {
        const shortLabel = id.length > 10 ? id.slice(-6) : name || id
        const isPlaying = playing === id
        return (
          <span className="catalog-tag voice-tag" key={id} title={name && name !== id ? `${name} (${id})` : id}>
            <button type="button" aria-pressed={selected === id} onClick={() => onSelect(id)}>
              {shortLabel}
            </button>
            <button
              type="button"
              aria-label={(isPlaying ? '停止试听 ' : '试听 ') + shortLabel}
              onClick={() => void listen(id)}
            >
              {isPlaying ? <Square size={13} fill="currentColor" /> : <Volume2 size={15} />}
            </button>
          </span>
        )
      })}
      {previewError && (
        <small className="voice-note" role="alert">
          {previewError}
        </small>
      )}
    </>
  )
}

function Config() {
  const { data, close, toast } = useStudio()
  const [kind, setKind] = useState<Kind>('llm')
  const [showGuide, setShowGuide] = useState(false)
  const [d, edit] = useState({
    llm_base_url: data.user.base,
    llm_model: data.user.model,
    voice_id: data.user.voice,
    llm_status: '',
    dashscope_status: '',
    masked_llm_key: '',
    masked_dashscope_key: '',
    has_effective_llm: false,
    has_effective_dashscope: false,
  })
  const [providerKey, setProviderKey] = useState('deepseek')
  const [llmKey, setLlmKey] = useState('')
  const [dsKey, setDsKey] = useState('')
  const [models, listModels] = useState<string[]>([])
  const [voices, listVoices] = useState<{ id: string; name: string }[]>([])
  const [llmConfirmed, setLlmConfirmed] = useState(false)
  const [voiceConfirmed, setVoiceConfirmed] = useState(false)
  const [originalBase, rememberBase] = useState('')
  const [loaded, ready] = useState(false)
  const { busy, error, run, setError } = useAction()
  const [action, setAction] = useState<Kind | 'save'>()
  const querying = busy && action === kind

  useEffect(() => {
    void run(async () => {
      const config = await api<typeof d>('settings/api-config')
      edit(config)
      rememberBase(config.llm_base_url)
      setProviderKey(detectProvider(config.llm_base_url))
      ready(true)
    })
  }, [])

  const llmReady = (!!llmKey.trim() || d.has_effective_llm) && !!d.llm_model.trim()
  const voiceReady = (!!dsKey.trim() || d.has_effective_dashscope) && !!d.voice_id.trim()
  const activeStatus = kind === 'llm' ? d.llm_status : d.dashscope_status
  const activeProvider = providers[providerKey] || providers.deepseek

  const handleProviderChange = (nextKey: string) => {
    setProviderKey(nextKey)
    listModels([])
    setLlmConfirmed(false)
    setError('')
    const presetBase = providers[nextKey]?.base || ''
    if (nextKey !== 'custom' && presetBase) {
      edit((prev) => ({ ...prev, llm_base_url: presetBase }))
    }
  }

  const fetchCatalog = () =>
    run(async () => {
      setAction(kind)
      if (kind === 'llm') {
        const { models: list } = await api<{ models: string[] }>('llm/models', 'POST', {
          base_url: d.llm_base_url,
          api_key: llmKey.trim() || undefined,
        })
        if (!list.length) throw Error('未找到可用的模型，可直接填写模型 ID。')
        listModels(list)
        setLlmConfirmed(true)
        if (!d.llm_model || !list.includes(d.llm_model)) {
          const preferred = list.includes('deepseek-flash') ? 'deepseek-flash' : list[0]
          edit((prev) => ({ ...prev, llm_model: preferred }))
        }
      } else {
        const { voices: list } = await api<{ voices: { id: string; name: string }[] }>('voice/voices', 'POST', {
          dashscope_api_key: dsKey.trim() || undefined,
        })
        listVoices(list)
        setVoiceConfirmed(true)
        if (!list.length) {
          throw Error('未找到可用音色，可点击「定制音色」在百炼创建后再点确认刷新。')
        }
        if (!d.voice_id || !list.some((v) => v.id === d.voice_id)) {
          edit((prev) => ({ ...prev, voice_id: list[0].id }))
        }
      }
    })

  const save = () =>
    run(async () => {
      setAction('save')
      const hasLlm = !!llmKey.trim() || d.llm_status === 'personal'
      const hasDs = !!dsKey.trim() || d.dashscope_status === 'personal'
      if (hasLlm !== hasDs) {
        throw Error('自备 API 时必须同时提供语言模型和语音模型 API Key，不能只提供一种')
      }
      await api('settings/api-config', 'PUT', {
        llm_base_url: d.llm_base_url,
        llm_model: d.llm_model,
        voice_id: d.voice_id,
        llm_api_key: llmKey.trim() || undefined,
        dashscope_api_key: dsKey.trim() || undefined,
      })
      close()
      toast('模型与音色已保存')
    })

  const canQuery = loaded && !busy && (kind === 'llm' ? !!llmKey.trim() || d.has_effective_llm : !!dsKey.trim() || d.has_effective_dashscope)

  return (
    <Sheet title="模型与语音" size="wide model-settings">
      <form
        className="form settings-reg service-form"
        noValidate
        onPointerDown={ripple}
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        <div className="service-toolbar">
          <Segment
            label="服务类型"
            value={kind}
            options={[
              [
                'llm',
                <>
                  <span className="service-step" aria-hidden="true">
                    {llmReady ? <Check size={14} /> : 1}
                  </span>
                  <span>语言模型</span>
                </>,
              ],
              [
                'voice',
                <>
                  <span className="service-step" aria-hidden="true">
                    {voiceReady ? <Check size={14} /> : 2}
                  </span>
                  <span>语音模型</span>
                </>,
              ],
            ]}
            onChange={(next) => {
              setKind(next)
              setError('')
            }}
          />
          <div className="service-meta">
            {(loaded || busy) && (
              <span className="status-pill" role="status">
                {loaded ? sourceLabel(activeStatus) : '正在读取设置'}
              </span>
            )}
            <button
              type="button"
              className="quiet teal guide-toggle"
              aria-expanded={showGuide}
              onClick={() => setShowGuide((v) => !v)}
            >
              <BookOpen size={15} />
              {showGuide ? '收起教程' : '配置教程'}
            </button>
          </div>
        </div>

        <div className="service-panel" key={kind}>
          {showGuide && (
            <SettingsApiGuide
              kind={kind}
              providerKey={kind === 'voice' ? 'qwen' : providerKey}
              hasKey={kind === 'llm' ? !!llmKey.trim() : !!dsKey.trim()}
              hasSavedKey={kind === 'llm' ? d.has_effective_llm : d.has_effective_dashscope}
              status={activeStatus}
              busy={busy}
              hasOptions={kind === 'llm' ? models.length > 0 : voices.length > 0}
              hasSelection={kind === 'llm' ? !!d.llm_model.trim() : !!d.voice_id.trim()}
              onSwitchKind={() => {
                setKind(kind === 'llm' ? 'voice' : 'llm')
                setError('')
              }}
            />
          )}

          {kind === 'llm' ? (
            <>
              <div className="catalog-key">
                <div className="provider-select-wrap">
                  <small>服务提供商</small>
                  <Choice aria-label="语言模型服务提供商" value={providerKey} onValue={handleProviderChange}>
                    {Object.entries(providers).map(([k, p]) => (
                      <option key={k} value={k}>
                        {p.name}
                      </option>
                    ))}
                  </Choice>
                </div>
                <Field
                  label="模型 API Key"
                  type="password"
                  value={llmKey}
                  placeholder={
                    d.llm_status === 'personal' && d.masked_llm_key
                      ? `已保存自备密钥 ${d.masked_llm_key}，留空沿用`
                      : d.llm_status === 'system'
                        ? '当前由平台提供，留空沿用（如需自备请粘贴密钥）'
                        : '粘贴 API Key'
                  }
                  autoComplete="off"
                  onChange={(v) => {
                    setLlmKey(v)
                    setLlmConfirmed(false)
                  }}
                />
              </div>

              {(providerKey === 'custom' || originalBase !== d.llm_base_url) && (
                <Field
                  label="模型 API 地址"
                  type="url"
                  value={d.llm_base_url}
                  placeholder="https://api.deepseek.com"
                  hint={
                    originalBase && originalBase !== d.llm_base_url && !llmKey.trim()
                      ? '请核对服务地址。留空密钥时，平台会使用已有配置连接该地址。'
                      : undefined
                  }
                  onChange={(llm_base_url) => {
                    edit({ ...d, llm_base_url })
                    listModels([])
                    setLlmConfirmed(false)
                  }}
                />
              )}

              <div className="catalog-row">
                <button
                  className="ripple load-options"
                  type="button"
                  disabled={!canQuery}
                  aria-busy={querying}
                  onClick={() => void fetchCatalog()}
                >
                  {querying ? <LoaderCircle aria-hidden="true" /> : llmConfirmed && <Check aria-hidden="true" />}
                  确认
                </button>
                <div className="catalog-choice" role="group" aria-label="可用模型" aria-live="polite">
                  {!llmKey.trim() && !d.has_effective_llm && activeProvider.console && (
                    <a
                      className="quiet key-link"
                      href={activeProvider.console}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      获取密钥
                      <ArrowUpRight size={15} />
                    </a>
                  )}
                  {models.map((m) => (
                    <button
                      type="button"
                      className="catalog-tag"
                      key={m}
                      aria-pressed={d.llm_model === m}
                      onClick={() => edit({ ...d, llm_model: m })}
                    >
                      {m}
                      {m === 'deepseek-flash' && '（推荐）'}
                    </button>
                  ))}
                  {!models.length && (llmKey.trim() || d.has_effective_llm) && (
                    <span className="catalog-placeholder">点击左侧「确认」拉取可用模型列表，或直接填写下方模型 ID</span>
                  )}
                </div>
              </div>

              <Field
                label="语言模型 ID"
                value={d.llm_model}
                placeholder="例如 deepseek-flash"
                onChange={(llm_model) => edit({ ...d, llm_model })}
              />
            </>
          ) : (
            <>
              <div className="catalog-key">
                <div className="reg-input filled provider-name">
                  <input id="settings-voice-provider" readOnly value="阿里云百炼" title={voiceModel} />
                  <label htmlFor="settings-voice-provider">服务提供商</label>
                </div>
                <Field
                  label="百炼 API Key"
                  type="password"
                  value={dsKey}
                  placeholder={
                    d.dashscope_status === 'personal' && d.masked_dashscope_key
                      ? `已保存自备密钥 ${d.masked_dashscope_key}，留空沿用`
                      : d.dashscope_status === 'system'
                        ? '当前由平台提供，留空沿用（如需自备请粘贴密钥）'
                        : '粘贴百炼 API Key'
                  }
                  autoComplete="off"
                  onChange={(v) => {
                    setDsKey(v)
                    setVoiceConfirmed(false)
                  }}
                />
              </div>

              <div className="catalog-row">
                <button
                  className="ripple load-options"
                  type="button"
                  disabled={!canQuery}
                  aria-busy={querying}
                  onClick={() => void fetchCatalog()}
                >
                  {querying ? <LoaderCircle aria-hidden="true" /> : voiceConfirmed && <Check aria-hidden="true" />}
                  确认
                </button>
                <div className="catalog-choice" role="group" aria-label="可用音色" aria-live="polite">
                  {!dsKey.trim() && !d.has_effective_dashscope && (
                    <a
                      className="quiet key-link"
                      href={providers.qwen.console}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      获取密钥
                      <ArrowUpRight size={15} />
                    </a>
                  )}
                  {voices.length > 0 && (
                    <AdminVoiceTags
                      voices={voices}
                      selected={d.voice_id}
                      dashscopeKey={dsKey}
                      onSelect={(voice_id) => edit({ ...d, voice_id })}
                    />
                  )}
                  <a
                    className="catalog-tag custom-voice"
                    href={voiceDesign}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={'前往百炼音色设计，选择 ' + voiceModel}
                  >
                    定制音色
                    <ArrowUpRight size={15} />
                  </a>
                </div>
              </div>

              {voices.length > 0 && (
                <small className="preview-cost">试听会触发语音合成，百炼将按 API 用量计费。</small>
              )}

              <Field
                label="访谈音色 ID"
                value={d.voice_id}
                placeholder="例如 cosyvoice-v3.5-flash-..."
                onChange={(voice_id) => edit({ ...d, voice_id })}
              />
            </>
          )}
        </div>

        {error && <p role="alert">{error}</p>}
        <footer className="actions">
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn ripple" disabled={!loaded || busy} aria-busy={busy && action === 'save'}>
            {busy && action === 'save' ? '保存中…' : '保存设置'}
          </button>
        </footer>
      </form>
    </Sheet>
  )
}

function Feedback() {
  const { close } = useStudio()
  const { busy, run, error } = useAction()
  const [message, change] = useState('')
  const [ticket, setTicket] = useState('')
  return (
    <Sheet title="问题与反馈">
      <form
        className="form settings-reg"
        onPointerDown={ripple}
        onSubmit={(e) => {
          e.preventDefault()
          if (busy || !message.trim()) return
          void run(async () => {
            const result = await api<{ id: string }>('tickets', 'POST', { content: message.trim() })
            if (!result.id) throw Error('未收到工单编号')
            setTicket(result.id)
            change('')
          })
        }}
      >
        <p className="hint">遇到使用问题或有改进建议，可直接提交工单，我们会在站内信中跟进回复。</p>
        <Field
          label="问题描述"
          rows={5}
          value={message}
          maxLength={4000}
          required
          placeholder="请描述您遇到的情况、操作步骤或期待效果"
          onChange={(v) => {
            change(v)
            setTicket('')
          }}
        />
        {error && <p role="alert">{error}</p>}
        {ticket && (
          <div className="notice ticket-ok" role="status">
            <Check size={16} />
            <span>已收到工单 {ticket}，处理进展将通过站内信通知您。</span>
          </div>
        )}
        <footer className="actions">
          <a
            className="quiet teal push"
            href={'mailto:support@example.com?subject=远见问题与反馈&body=' + encodeURIComponent(message)}
          >
            <Mail size={15} />
            support@example.com
          </a>
          <button type="button" className="btn light" onClick={close}>
            关闭
          </button>
          <button className="btn ripple" disabled={busy || !message.trim()}>
            提交工单
          </button>
        </footer>
      </form>
    </Sheet>
  )
}

function Password() {
  const { close, toast } = useStudio()
  const { run, busy, error } = useAction()
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [tried, setTried] = useState(false)

  const long = newPassword.length >= 6
  const mixed = /[a-zA-Z]/.test(newPassword) && /\d/.test(newPassword)
  const score = !long ? 1 : newPassword.length >= 12 || (mixed && /[^a-zA-Z0-9]/.test(newPassword)) ? 3 : mixed ? 2 : 1
  const strength = ['低', '中', '高'][score - 1]

  return (
    <Sheet title="修改密码">
      <form
        className="form settings-reg"
        noValidate
        onPointerDown={ripple}
        onSubmit={(e) => {
          e.preventDefault()
          setTried(true)
          if (!oldPassword || !long) return
          void run(async () => {
            await api('change-password', 'POST', {
              old_password: oldPassword,
              new_password: newPassword,
            })
            close()
            toast('密码已修改')
          })
        }}
      >
        <div className="reg-fields">
          <Field
            label="原密码"
            type="password"
            name="old_password"
            autoComplete="current-password"
            required
            value={oldPassword}
            error={tried && !oldPassword ? '请输入原密码' : ''}
            onChange={setOldPassword}
          />
          <Field
            label="新密码"
            type="password"
            name="new_password"
            autoComplete="new-password"
            required
            value={newPassword}
            error={tried && !long ? '新密码至少 6 位' : ''}
            hint={
              newPassword ? (
                <span className="pwd-note">
                  <span className="pwd-meter" data-score={score}>
                    {[1, 2, 3].map((n) => (
                      <i key={n} data-on={n <= score} />
                    ))}
                    <b>强度 · {strength}</b>
                  </span>
                </span>
              ) : (
                '至少 6 位，建议同时包含字母与数字'
              )
            }
            onChange={setNewPassword}
          />
        </div>
        {error && <p role="alert">{error}</p>}
        <footer className="actions">
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn ripple" disabled={busy}>
            修改密码
          </button>
        </footer>
      </form>
    </Sheet>
  )
}

function MessageLink({ link }: { link?: string }) {
  const { open } = useStudio()
  if (link === 'settings/models')
    return <button className="btn light" onClick={() => open(<Config />)}>配置模型与语音</button>
  if (link?.startsWith('https://'))
    return <a className="quiet teal" href={link} target="_blank" rel="noopener noreferrer">查看详情</a>
  return null
}

export function ImportantMessage({ id }: { id: string }) {
  const { data, close } = useStudio()
  const message = data.notifications.find(n => n.id === id)
  const body = useRef<HTMLParagraphElement>(null)
  // Start on the dialog itself. Tab still reaches the close button with a visible focus ring.
  useEffect(() => { body.current?.closest('dialog')?.focus() }, [id])
  return <Sheet title={message?.title || '重要通知'}>
    <p ref={body}>{message?.content}</p>
    <div className="pay-actions">
      <button className="quiet" onClick={close}>知道了</button>
      <MessageLink link={message?.payload?.link} />
    </div>
  </Sheet>
}

export function Notifications() {
  const { data, set, refresh } = useStudio()
  const { run, busy, error } = useAction()
  const [merge, preview] = useState<{ id: string; token: string; names: string[] }>()
  const update = (id: string, action: string, approved?: string) =>
    run(async () => {
      const path = 'transfers/' + id + '/'
      const merge_token = approved || null
      if (action === 'accept' && approved === undefined) {
        const check = await api<{
          merge_token: string | null
          topics: { name: string }[]
          knowledge_bases: { name: string }[]
        }>(path + 'merge-preview')
        if (check.merge_token) {
          preview({
            id,
            token: check.merge_token,
            names: [...check.topics, ...check.knowledge_bases].map((x) => x.name),
          })
          return
        }
      }
      preview(undefined)
      if (action === 'cancel') await api(path + 'cancel', 'POST')
      else await api(path + 'action', 'POST', { action, merge_token })
      await refresh()
    })
  // Attach transfer controls to the latest matching message. Outbound or older
  // pending requests can exist without a corresponding notification in this page.
  const remaining = new Map(data.transfers.map((t) => [t.id, t]))
  const messages = data.notifications.map((n) => {
    const t = remaining.get(n.payload?.transfer_id || '')
    if (t) remaining.delete(t.id)
    return { id: n.id, time: n.created_at, title: n.title, content: n.content, t }
  })
  for (const t of remaining.values())
    messages.push({
      id: t.id,
      time: t.created,
      title: t.from + ' → ' + t.to + ' · ' + t.people.length + ' 人',
      content: t.note,
      t,
    })
  messages.sort((a, b) => Date.parse(b.time) - Date.parse(a.time))
  return (
    <Sheet title="通知">
      <div className="line">
        <small>共 {messages.length} 条</small>
        <button
          className="quiet teal"
          disabled={busy || !data.unread}
          onClick={() =>
            void run(async () => {
              await api('notifications/read-all', 'POST')
              set((w) => ({
                ...w,
                notifications: w.notifications.map(n => ({ ...n, is_read: true })),
                unread: 0,
                read: !w.transfers.some((t) => !t.outgoing && t.status === '待接收'),
              }))
            })
          }
        >
          {!data.unread ? '全部已读' : '标为已读'}
        </button>
      </div>
      <div className="inbox">
        {messages.map(({ id, title, content, t }) => (
          <article key={id}>
            <div className="line">
              <b>{title}</b>
              {t && <small>{t.status}</small>}
            </div>
            {content && <p>{content}</p>}
            <MessageLink link={data.notifications.find(n => n.id === id)?.payload?.link} />
            {t && (
              <>
                <small>{t.people.join('、')}</small>
                {t.status === '待接收' &&
                  (t.outgoing ? (
                    <button disabled={busy} className="quiet" onClick={() => void update(t.id, 'cancel')}>
                      撤回转移
                    </button>
                  ) : merge?.id === t.id ? (
                    <div className="merge-preview">
                      <h4>确认合并同名资源</h4>
                      <p>{merge.names.join('、')}</p>
                      <div className="tools">
                        <button className="quiet" onClick={() => preview(undefined)}>
                          取消
                        </button>
                        <button
                          className="quiet"
                          disabled={busy}
                          onClick={() => void update(t.id, 'accept', '')}
                        >
                          保留副本
                        </button>
                        <button
                          disabled={busy}
                          className="btn"
                          onClick={() => void update(t.id, 'accept', merge.token)}
                        >
                          合并并接收
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="tools">
                      <button disabled={busy} className="quiet" onClick={() => void update(t.id, 'reject')}>
                        拒绝
                      </button>
                      <button disabled={busy} className="btn" onClick={() => void update(t.id, 'accept')}>
                        接收
                      </button>
                    </div>
                  ))}
              </>
            )}
          </article>
        ))}
      </div>
      {!messages.length && <Empty>暂无通知</Empty>}
      {error && <p role="alert">{error}</p>}
    </Sheet>
  )
}
