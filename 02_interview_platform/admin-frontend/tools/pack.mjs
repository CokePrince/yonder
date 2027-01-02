// Produce a double-clickable copy of the demo, without changing the normal Vite output.
import { readFileSync as read, writeFileSync } from 'node:fs'
import { extname, resolve } from 'node:path'
import { build } from 'vite'

const mime = { '.woff2': 'font/woff2', '.webp': 'image/webp', '.svg': 'image/svg+xml' }
function dataUrl(file) {
  const type = mime[extname(file)]
  if (!type) throw Error('Unsupported inline asset ' + file)
  return 'data:' + type + ';base64,' + read(file).toString('base64')
}
const asset = (file) => resolve('dist/assets', file)
const index = read('dist/index.html', 'utf8')
const mark = dataUrl('dist/mark.svg')
const css = read('dist/' + index.match(/<link rel="stylesheet".*?href="([^"]+)"/)[1], 'utf8').replace(
  /url\((\.\.?\/[^)]+)\)/g,
  (_, file) => 'url(' + dataUrl(asset(file)) + ')',
)
// The web build loads each export library on demand. Fold those chunks back
// into the single-file edition so exports work under file:// too.
const standalone = await build({
  build: { write: false, rollupOptions: { input: 'index.html', output: { inlineDynamicImports: true } } },
  logLevel: 'warn',
})
const js = standalone.output
  .find((item) => item.type === 'chunk' && item.isEntry)
  .code.replace(/new URL\("([^"]+\.webp)",import\.meta\.url\)\.href/g, (_, file) =>
    JSON.stringify(dataUrl(asset(file))),
  )
const licenses = [
  'react',
  'react-dom',
  'scheduler',
  'lucide-react',
  'docx',
  'nanoid',
  'fflate',
  'pako',
  '@pdf-lib/upng',
].map((name) => [name, 'node_modules/' + name + '/LICENSE'])
for (const name of ['pdf-lib', '@pdf-lib/standard-fonts'])
  licenses.push([name, 'node_modules/' + name + '/LICENSE.md'])
licenses.push(['tslib', 'node_modules/tslib/LICENSE.txt'])
for (const name of ['Manrope', 'NotoSansSC', 'NotoSerifSC'])
  licenses.push([name, 'public/fonts/' + name + '-OFL.txt'])
const notice = licenses.map(([name, path]) => name + '\n' + read(path, 'utf8')).join('\n\n')
function pack(file, html, styles, script) {
  const result = html
    // An export template inside the bundle can contain its own closing body tag.
    .replace('</body>', () => '<script type="text/plain" id="licenses">' + notice + '</script></body>')
    .replace(/<link rel="preload".+?\/>/, '')
    .replace(/<link rel="stylesheet".*?>/, () => '<style>' + styles + '</style>')
    .replace(
      /<script .*?<\/script>/,
      () => '<script type="module">' + script.replace(/<\/script/gi, '<\\/script') + '</script>',
    )
    .replaceAll('./mark.svg', mark)
  writeFileSync(file, result)
  console.log('Offline demo ' + file + ' (' + Math.ceil(Buffer.byteLength(result) / 1024) + ' KiB)')
}
pack('dist/Yonder.html', index, css, js)

// Keep the comparison controls and all six examples out of the app entry point.
const { output } = await build({
  build: { write: false, rollupOptions: { input: 'arrivals.html' } },
  logLevel: 'warn',
})
pack(
  'dist/Arrivals.html',
  output.find((item) => item.fileName === 'arrivals.html').source,
  output.find((item) => item.fileName.endsWith('.css')).source,
  output.find((item) => item.type === 'chunk' && item.isEntry).code,
)
