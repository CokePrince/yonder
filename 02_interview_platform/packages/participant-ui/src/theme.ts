/**
 * Theme color system and palette derivation algorithm for 02 Interview Platform.
 * Generates cohesive complementary colors, background tints, borders, typography,
 * dock gradients, and SVG background filters for any given primary theme color.
 */

import { getInkMountainDataUri, deriveInkPalette, INK_PAPER_DEFAULT } from './inkWash'

export type ThemePreset = {
  id: string
  name: string
  primary: string
  description: string
}

export const DEFAULT_THEME_PRIMARY = '#1e594a'

export const THEME_PRESETS: ThemePreset[] = [
  { id: 'teal', name: '水鸭青 (默认)', primary: DEFAULT_THEME_PRIMARY, description: '雅致内敛的冷调松青色，远见视觉默认色彩' },
  { id: 'navy', name: '黛蓝', primary: '#1e3a8a', description: '沉稳深邃的研学经典蓝' },
  { id: 'azure', name: '天青', primary: '#0284c7', description: '明朗澄澈的科技晴空色' },
  { id: 'emerald', name: '翠竹', primary: '#059669', description: '清新自然的生命翠绿' },
  { id: 'forest', name: '松柏绿', primary: '#15803d', description: '端庄厚重的常青古木绿' },
  { id: 'olive', name: '竹青', primary: '#4d7c0f', description: '素雅淡然的草木绿' },
  { id: 'indigo', name: '暮靛', primary: '#4338ca', description: '典雅深邃的知识紫蓝' },
  { id: 'purple', name: '远山紫', primary: '#7e22ce', description: '灵动高贵的空山紫烟' },
  { id: 'rose', name: '胭脂红', primary: '#be123c', description: '温润典雅的东方绯红' },
  { id: 'vermilion', name: '朱砂', primary: '#c2410c', description: '传统中国朱漆暖红' },
  { id: 'amber', name: '古铜赭', primary: '#b45309', description: '温和典雅的琥珀赤金' },
  { id: 'slate', name: '玄石灰', primary: '#334155', description: '中性极简的石墨深灰' },
]

// ---------------------------------------------------------------------------
// Color Space Conversions
// ---------------------------------------------------------------------------

export function hexToRgb(hexColor: string): [number, number, number] {
  let hex = hexColor.replace('#', '').trim()
  if (hex.length === 3) {
    hex = hex.split('').map(c => c + c).join('')
  }
  if (hex.length !== 6) {
    return [30, 89, 74] // Fallback to default teal #1e594a
  }
  const num = parseInt(hex, 16)
  if (isNaN(num)) return [30, 89, 74]
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255]
}

export function rgbToHex(r: number, g: number, b: number): string {
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)))
  return `#${[clamp(r), clamp(g), clamp(b)].map(x => x.toString(16).padStart(2, '0')).join('')}`
}

export function rgbToHsl(r: number, g: number, b: number): [number, number, number] {
  const rNorm = r / 255
  const gNorm = g / 255
  const bNorm = b / 255
  const max = Math.max(rNorm, gNorm, bNorm)
  const min = Math.min(rNorm, gNorm, bNorm)
  let h = 0
  let s = 0
  const l = (max + min) / 2

  if (max !== min) {
    const d = max - min
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
    switch (max) {
      case rNorm:
        h = (gNorm - bNorm) / d + (gNorm < bNorm ? 6 : 0)
        break
      case gNorm:
        h = (bNorm - rNorm) / d + 2
        break
      case bNorm:
        h = (rNorm - gNorm) / d + 4
        break
    }
    h = h * 60
  }
  return [Math.round(h), s, l]
}

export function hslToRgb(h: number, s: number, l: number): [number, number, number] {
  let r: number, g: number, b: number

  if (s === 0) {
    r = g = b = l
  } else {
    const hue2rgb = (p: number, q: number, t: number) => {
      let tNorm = t
      if (tNorm < 0) tNorm += 1
      if (tNorm > 1) tNorm -= 1
      if (tNorm < 1 / 6) return p + (q - p) * 6 * tNorm
      if (tNorm < 1 / 2) return q
      if (tNorm < 2 / 3) return p + (q - p) * (2 / 3 - tNorm) * 6
      return p
    }

    const q = l < 0.5 ? l * (1 + s) : l + s - l * s
    const p = 2 * l - q
    const hNorm = h / 360
    r = hue2rgb(p, q, hNorm + 1 / 3)
    g = hue2rgb(p, q, hNorm)
    b = hue2rgb(p, q, hNorm - 1 / 3)
  }

  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)]
}

export function hslToHex(h: number, s: number, l: number): string {
  const [r, g, b] = hslToRgb(h, Math.max(0, Math.min(1, s)), Math.max(0, Math.min(1, l)))
  return rgbToHex(r, g, b)
}

/** Mix two colors with a given ratio (0 = color1, 1 = color2) */
export function mixColors(hex1: string, hex2: string, weight: number): string {
  const [r1, g1, b1] = hexToRgb(hex1)
  const [r2, g2, b2] = hexToRgb(hex2)
  const w = Math.max(0, Math.min(1, weight))
  return rgbToHex(r1 + (r2 - r1) * w, g1 + (g2 - g1) * w, b1 + (b2 - b1) * w)
}

// ---------------------------------------------------------------------------
// Full Derived Palette Structure
// ---------------------------------------------------------------------------

export type DerivedPalette = {
  // Core Primary Colors
  primary: string
  primary_hover: string
  primary_active: string
  primary_dark: string
  primary_darker: string

  // Light / Transparent / Surface Tint Series
  primary_light: string
  primary_light_15: string
  primary_light_25: string
  primary_surface: string       // Opaque subtle tint mixed with white for pills
  primary_surface_hover: string // Slightly darker tint for hovered pills
  primary_surface_active: string

  // Borders & Outlines
  primary_border: string
  border_subtle: string
  border_input: string

  // Shadows & Glow
  primary_shadow: string
  primary_focus: string

  // Typography with Harmonious Theme Tints
  text_title: string   // Very deep ink tone with theme undertone
  text_main: string    // Regular body text
  text_sub: string     // Secondary descriptive text
  text_muted: string   // Muted notes

  // Gradients & Rich Atmospheric Tones
  gradient: string
  gradient_hover: string
  dock_gradient: string
  dock_glow: string
  dock_bg1: string
  dock_bg2: string
  dock_bg3: string

  // Background & Canvas Tints
  bg_page: string      // Gentle desktop viewport background with 1.5% theme tint
  bg_parchment: string // Mobile screen parchment base
  bg_subtle: string    // Sidebar subtle tint
  bg_glow1: string     // Fullscreen radial atmosphere 1
  bg_glow2: string     // Fullscreen radial atmosphere 2

  // Voice Waves & Indicator
  wave_color: string
  wave_shadow: string

  // Assistant & User Bubbles
  bubble_assistant: string
  bubble_assistant_text: string

  // Mountain Illustration Background & Filter
  mountain_bg: string
  mountain_filter: string
  mountain_hue_delta: number
  mountain_palette: string[]
}

// ---------------------------------------------------------------------------
// Palette Derivation Algorithm
// ---------------------------------------------------------------------------

/**
 * Derives a full design-system palette from a single primary hex color.
 * Works consistently across cool, warm, high-saturation, and muted tones.
 */
export function derivePalette(primaryHex: string): DerivedPalette {
  const [r, g, b] = hexToRgb(primaryHex)
  const [h, s, l] = rgbToHsl(r, g, b)

  // 1. Core Primary Shades
  // Hover: slightly adjust luminance (brighten if dark, deepen if light)
  const hoverL = l < 0.25 ? Math.min(1, l + 0.08) : Math.max(0, l - 0.06)
  const hoverHex = hslToHex(h, s, hoverL)
  const activeL = Math.max(0, l - 0.10)
  const activeHex = hslToHex(h, s, activeL)

  const darkHex = hslToHex(h, Math.min(1, s * 1.05), Math.max(0.12, l * 0.72))
  const darkerHex = hslToHex(h, Math.min(1, s * 1.1), Math.max(0.08, l * 0.50))

  // 2. Tints & Surfaces (Blended with parchment/white)
  // Subtle pill surface: 91% white + 9% theme color with soft saturation
  const surfaceHex = hslToHex(h, Math.min(0.40, s * 0.75), 0.94)
  const surfaceHoverHex = hslToHex(h, Math.min(0.45, s * 0.8), 0.90)
  const surfaceActiveHex = hslToHex(h, Math.min(0.50, s * 0.85), 0.85)

  // 3. Borders
  const borderSubtleHex = hslToHex(h, Math.min(0.28, s * 0.5), 0.92)
  const borderInputHex = hslToHex(h, Math.min(0.32, s * 0.55), 0.82)

  // 4. Typography (Deep ink infused with the theme's hue)
  const textTitleHex = hslToHex(h, Math.min(0.60, s * 0.9), 0.14)
  const textMainHex = hslToHex(h, Math.min(0.50, s * 0.8), 0.18)
  const textSubHex = hslToHex(h, Math.min(0.32, s * 0.5), 0.42)
  const textMutedHex = hslToHex(h, Math.min(0.22, s * 0.4), 0.56)

  // 5. Page & Canvas Backgrounds (宣纸底色与主题色温润绑定)
  // 中国传统宣纸古色（Warm Xuan Paper Base）为 #f7f6f1 (RGB: 247, 246, 241)
  // 默认水鸭青下直接使用设计稿基准宣纸色 #f7f6f1；其他主题色融入 3% 微量主题色润色，保持天然纸材质感，绝不发冷苍白。
  const isDefaultTeal =
    primaryHex.toLowerCase() === DEFAULT_THEME_PRIMARY.toLowerCase() ||
    primaryHex.toLowerCase() === '#1e5749'
  const bgParchmentHex = isDefaultTeal
    ? INK_PAPER_DEFAULT
    : mixColors(INK_PAPER_DEFAULT, primaryHex, 0.03)

  // 桌面视口背景与次级背景：保持宣纸材质的统一延伸与微调层次
  const bgPageHex = mixColors(bgParchmentHex, '#f5f4ef', 0.5)
  const bgSubtleHex = mixColors(bgParchmentHex, primaryHex, 0.04)

  // 6. Atmosphere Glows for Interview Screen
  const bgGlow1 = hslToHex(h, Math.min(0.40, s * 0.6), 0.91)
  const bgGlow2 = hslToHex(h, Math.min(0.32, s * 0.5), 0.93)

  // 7. Dock Gradient & Elements
  const dockBg1 = hslToHex(h, Math.min(0.65, s * 0.9), 0.12)
  const dockBg2 = hslToHex(h, Math.min(0.60, s * 0.85), 0.18)
  const dockBg3 = hslToHex(h, Math.min(0.68, s * 0.95), 0.14)
  const dockGlow = `rgba(${r}, ${g}, ${b}, 0.65)`

  // 8. Voice Wave Elements
  const waveColor = hslToHex(h, Math.min(0.55, s * 0.8), 0.78)
  const waveShadow = `rgba(${r}, ${g}, ${b}, 0.40)`

  // 9. Chat Bubbles
  const bubbleAssistant = hslToHex(h, Math.min(0.25, s * 0.4), 0.95)
  const bubbleAssistantText = hslToHex(h, Math.min(0.50, s * 0.8), 0.22)

  // 10. Mountain Illustration Authentic Ink Pigment Derivation
  // Base reference is teal #1e594a: H = 165deg, S = 0.50, L = 0.23
  const mountainPalette = deriveInkPalette(primaryHex, bgParchmentHex)

  // When default teal, use the optimized public static SVG asset directly
  // When another theme is chosen, generate the authentic 11-tier physical ink data URI
  const mountainBg = isDefaultTeal
    ? "url('/images/start_mountain_bg.svg')"
    : `url("${getInkMountainDataUri(primaryHex, bgParchmentHex)}")`

  // Since the SVG already renders the authentic physical pigment color directly,
  // CSS hue-rotate filter is not needed and set to 'none' for maximum purity and zero-color-shift on parchment paper.
  const mountainFilter = 'none'

  const BASE_HUE = 165
  let hueDelta = Math.round(h - BASE_HUE)
  if (hueDelta > 180) hueDelta -= 360
  if (hueDelta < -180) hueDelta += 360

  return {
    primary: primaryHex,
    primary_hover: hoverHex,
    primary_active: activeHex,
    primary_dark: darkHex,
    primary_darker: darkerHex,

    primary_light: `rgba(${r}, ${g}, ${b}, 0.08)`,
    primary_light_15: `rgba(${r}, ${g}, ${b}, 0.15)`,
    primary_light_25: `rgba(${r}, ${g}, ${b}, 0.25)`,
    primary_surface: surfaceHex,
    primary_surface_hover: surfaceHoverHex,
    primary_surface_active: surfaceActiveHex,

    primary_border: `rgba(${r}, ${g}, ${b}, 0.25)`,
    border_subtle: borderSubtleHex,
    border_input: borderInputHex,

    primary_shadow: `rgba(${r}, ${g}, ${b}, 0.24)`,
    primary_focus: `rgba(${r}, ${g}, ${b}, 0.18)`,

    text_title: textTitleHex,
    text_main: textMainHex,
    text_sub: textSubHex,
    text_muted: textMutedHex,

    gradient: `linear-gradient(135deg, ${primaryHex}, ${darkHex})`,
    gradient_hover: `linear-gradient(135deg, ${hoverHex}, ${darkerHex})`,
    dock_gradient: `linear-gradient(110deg, ${dockBg1}, ${dockBg2} 56%, ${dockBg3})`,
    dock_glow: dockGlow,
    dock_bg1: dockBg1,
    dock_bg2: dockBg2,
    dock_bg3: dockBg3,

    bg_page: bgPageHex,
    bg_parchment: bgParchmentHex,
    bg_subtle: bgSubtleHex,
    bg_glow1: bgGlow1,
    bg_glow2: bgGlow2,

    wave_color: waveColor,
    wave_shadow: waveShadow,

    bubble_assistant: bubbleAssistant,
    bubble_assistant_text: bubbleAssistantText,

    mountain_bg: mountainBg,
    mountain_filter: mountainFilter,
    mountain_hue_delta: hueDelta,
    mountain_palette: mountainPalette,
  }
}

// ---------------------------------------------------------------------------
// Apply Theme to Document DOM
// ---------------------------------------------------------------------------

/**
 * Injects the complete derived palette into CSS variables on the document root,
 * ensuring all components, backgrounds, mountain illustrations, borders, and
 * text styles dynamically reflect the chosen primary theme.
 */
export function applyTheme(primaryHex: string) {
  const hex = (primaryHex && primaryHex.trim()) ? primaryHex.trim() : DEFAULT_THEME_PRIMARY
  const palette = derivePalette(hex)
  const root = document.documentElement

  // Enable smooth transition class
  if (!root.classList.contains('theme-smooth-transition')) {
    root.classList.add('theme-smooth-transition')
  }

  // General theme variables
  root.style.setProperty('--theme-primary', palette.primary)
  root.style.setProperty('--theme-primary-hover', palette.primary_hover)
  root.style.setProperty('--theme-primary-active', palette.primary_active)
  root.style.setProperty('--theme-primary-dark', palette.primary_dark)
  root.style.setProperty('--theme-primary-darker', palette.primary_darker)
  root.style.setProperty('--theme-primary-light', palette.primary_light)
  root.style.setProperty('--theme-primary-light-15', palette.primary_light_15)
  root.style.setProperty('--theme-primary-light-25', palette.primary_light_25)
  root.style.setProperty('--theme-primary-surface', palette.primary_surface)
  root.style.setProperty('--theme-primary-surface-hover', palette.primary_surface_hover)
  root.style.setProperty('--theme-primary-border', palette.primary_border)
  root.style.setProperty('--theme-primary-shadow', palette.primary_shadow)
  root.style.setProperty('--theme-primary-focus', palette.primary_focus)
  root.style.setProperty('--theme-gradient', palette.gradient)
  root.style.setProperty('--theme-gradient-hover', palette.gradient_hover)

  // Typography variables
  root.style.setProperty('--theme-text-title', palette.text_title)
  root.style.setProperty('--theme-text-main', palette.text_main)
  root.style.setProperty('--theme-text-sub', palette.text_sub)
  root.style.setProperty('--theme-text-muted', palette.text_muted)
  root.style.setProperty('--theme-ink', palette.text_title)

  // Background atmosphere variables
  root.style.setProperty('--theme-bg-page', palette.bg_page)
  root.style.setProperty('--theme-bg-parchment', palette.bg_parchment)
  root.style.setProperty('--theme-bg-subtle', palette.bg_subtle)
  root.style.setProperty('--theme-bg-glow1', palette.bg_glow1)
  root.style.setProperty('--theme-bg-glow2', palette.bg_glow2)
  root.style.setProperty('--theme-tile', palette.primary_surface)
  root.style.setProperty('--theme-tile-hover', palette.primary_surface_hover)
  root.style.setProperty('--theme-tile-selected', palette.primary_surface_active)

  // Dock & Voice waves
  root.style.setProperty('--theme-dock-bg1', palette.dock_bg1)
  root.style.setProperty('--theme-dock-bg2', palette.dock_bg2)
  root.style.setProperty('--theme-dock-bg3', palette.dock_bg3)
  root.style.setProperty('--theme-dock-glow', palette.dock_glow)
  root.style.setProperty('--theme-wave', palette.wave_color)
  root.style.setProperty('--theme-wave-shadow', palette.wave_shadow)

  // Chat bubbles
  root.style.setProperty('--theme-bubble-assistant', palette.bubble_assistant)
  root.style.setProperty('--theme-bubble-assistant-text', palette.bubble_assistant_text)

  // Vivid Design System mappings
  root.style.setProperty('--vivid-primary', palette.primary)
  root.style.setProperty('--vivid-primary-hover', palette.primary_hover)
  root.style.setProperty('--vivid-primary-active', palette.primary_active)
  root.style.setProperty('--vivid-brand-title', palette.text_title)
  root.style.setProperty('--vivid-text-main', palette.text_main)
  root.style.setProperty('--vivid-text-title', palette.text_title)
  root.style.setProperty('--vivid-text-sub', palette.text_sub)
  root.style.setProperty('--vivid-text-muted', palette.text_muted)
  root.style.setProperty('--vivid-bg-parchment', palette.bg_parchment)
  root.style.setProperty('--vivid-bg-pill', palette.primary_surface)
  root.style.setProperty('--vivid-bg-pill-hover', palette.primary_surface_hover)
  root.style.setProperty('--vivid-border-subtle', palette.border_subtle)
  root.style.setProperty('--vivid-border-input', palette.border_input)

  // Background ink mountain illustration adaptive physical pigment & filter
  root.style.setProperty('--theme-mountain-bg', palette.mountain_bg)
  root.style.setProperty('--theme-mountain-filter', palette.mountain_filter)
  root.style.setProperty('--theme-mountain-hue', `${palette.mountain_hue_delta}deg`)
  for (const layer of ['valley', 'slope', 'ridge'] as const) {
    root.style.setProperty(`--vivid-start-ink-${layer}`, `url("${getInkMountainDataUri(hex, palette.bg_parchment, layer)}")`)
  }

  try {
    localStorage.setItem('platform_theme_primary', hex)
  } catch {
    /* ignore storage errors */
  }
}

// ---------------------------------------------------------------------------
// Theme Initialization
// ---------------------------------------------------------------------------

export async function initThemeSystem() {
  // 1. If participant session has an active bound theme, respect participant's admin theme first
  try {
    const participantTheme = sessionStorage.getItem('participant_theme_primary')
    if (participantTheme) {
      applyTheme(participantTheme)
      return
    }
    const cached = localStorage.getItem('platform_theme_primary')
    if (cached) {
      applyTheme(cached)
    } else {
      applyTheme(DEFAULT_THEME_PRIMARY)
    }
  } catch {
    applyTheme(DEFAULT_THEME_PRIMARY)
  }

  // 2. If no participant session active, sync with server public theme (fallback to water-duck teal)
  const hasParticipantSession = !!localStorage.getItem('interview-session-v1') || !!sessionStorage.getItem('participant_theme_primary')
  if (!hasParticipantSession) {
    try {
      const res = await fetch('/api/theme')
      if (res.ok) {
        const data = await res.json()
        if (data?.current?.primary) {
          if (!sessionStorage.getItem('participant_theme_primary')) {
            applyTheme(data.current.primary)
          }
        }
      }
    } catch {
      // Keep default teal
    }
  }
}
