import { once } from 'node:events'
import { spawn } from 'node:child_process'
import assert from 'node:assert/strict'
export async function record(cdp, file, width, height) {
  const rate = 30
  const ff = spawn(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-y',
      '-f',
      'image2pipe',
      '-framerate',
      String(rate),
      '-vcodec',
      'mjpeg',
      '-i',
      'pipe:0',
      '-c:v',
      'libx264',
      '-threads',
      '4',
      '-preset',
      'veryfast',
      '-crf',
      '16',
      '-pix_fmt',
      'yuv420p',
      '-movflags',
      '+faststart',
      '-an',
      file,
    ],
    { windowsHide: true, stdio: ['pipe', 'ignore', 'inherit'] },
  )
  const finished = once(ff, 'close')
  let previous,
    first,
    n = 0,
    samples = 0
  function until(now) {
    while (previous && n < Math.round(rate * (now - first))) {
      ff.stdin.write(previous)
      n++
    }
  }
  // Chrome only reports changed frames. Hold each for its measured duration.
  cdp.on('Page.screencastFrame', ({ sessionId, metadata, data }) => {
    void cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {})
    const t = metadata.timestamp
    first ??= t
    until(t)
    previous = Buffer.from(data, 'base64')
    samples++
  })
  await cdp.send('Page.startScreencast', {
    format: 'jpeg',
    quality: 91,
    maxWidth: width,
    maxHeight: height,
    everyNthFrame: 1,
  })
  return async () => {
    await cdp.send('Page.stopScreencast')
    until(Date.now() / 1000)
    ff.stdin.end()
    const [code] = await finished
    assert.equal(code, 0)
    assert(samples > 60)
    console.log(file, (n / rate).toFixed(1) + ' s', samples + ' screen updates')
  }
}
