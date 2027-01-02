import { build } from 'esbuild'
import { resolve } from 'node:path'
import { readFileSync } from 'node:fs'

// Bundle only the participant React entry. Its CSS, font and platform theme live
// inside an opaque sandbox, including when Register is opened directly from disk.
export function participantFrame() {
  const id = 'virtual:participant02'
  let asAsset = false
  return {
    name: 'participant02',
    configResolved(config) {
      asAsset = config.command === 'build'
    },
    resolveId: (source) => (source === id ? '\0' + id : null),
    async load(source) {
      if (source !== '\0' + id) return
      const result = await build({
        entryPoints: ['participant02/preview.tsx'],
        bundle: true,
        minify: true,
        write: false,
        metafile: true,
        outdir: 'frame',
        jsx: 'automatic',
        target: 'es2022',
        loader: { '.ttf': 'dataurl', '.svg': 'dataurl' },
        plugins: [
          {
            name: '02-public',
            setup(build) {
              build.onResolve({ filter: /^\/(fonts|images)\// }, ({ path }) => ({
                path: resolve('../frontend/public', path.slice(1)),
              }))
            },
          },
        ],
      })
      for (const file of Object.keys(result.metafile.inputs)) this.addWatchFile(resolve(file))
      const content = (ext) => result.outputFiles.find((f) => f.path.endsWith(ext)).text
      const page = `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
        <style>${content('.css')}
        .vivid-viewport .vivid-nav-back-btn:disabled{opacity:.45;cursor:not-allowed}
        @media(prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important;scroll-behavior:auto!important}}</style>
        </head><body><div id="root"></div>
        <script type="text/plain" id="font-license">${readFileSync('../frontend/public/fonts/OFL.txt', 'utf8')}</script>
        <script>${content('.js').replace(/<\/script/gi, '<\\/script')}</script></body></html>`
      // Serve the self-contained document directly on the platform so the
      // parent never parses a JavaScript string containing the embedded font.
      if (asAsset) {
        const ref = this.emitFile({ type: 'asset', name: 'participant.html', source: page })
        return `export default { src: import.meta.ROLLUP_FILE_URL_${ref} }`
      }
      return 'export default ' + JSON.stringify({ srcDoc: page })
    },
  }
}
