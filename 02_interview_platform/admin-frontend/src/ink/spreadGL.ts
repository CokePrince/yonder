import { field, sh, sw } from './render'
import { frame, shapes } from './shapes'
import { openingRadii, poolSize, type Spread, type Stroke } from './spread'
import fragment from './spread.frag?raw'

const vertex = `#version 300 es
void main() {
  vec2 p = vec2(gl_VertexID == 1 ? 2. : 0., gl_VertexID == 2 ? 2. : 0.);
  gl_Position = vec4(2.*p-1., 0., 1.);
}`

// A single scratch surface serves all three canvases, including re-wetting.
export function spreadGL(maxSide: number, grain?: Uint8ClampedArray) {
  const surface = document.createElement('canvas')
  surface.width = surface.height = maxSide
  const gl = surface.getContext('webgl2', { antialias: false, depth: false, failIfMajorPerformanceCaveat: true })
  if (!gl) return
  const program = gl.createProgram()!
  for (const [kind, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const shader = gl.createShader(kind)!
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    gl.attachShader(program, shader)
    gl.deleteShader(shader)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const reason = gl.getProgramInfoLog(program)
    gl.deleteProgram(program)
    gl.getExtension('WEBGL_lose_context')?.loseContext()
    throw Error(reason || 'Ink shader could not link')
  }
  gl.useProgram(program)
  const loc = (name: string) => gl.getUniformLocation(program, name)
  const maps = ['grain', 'fibres', 'contour', 'pool'].map((name, index) => {
    const map = gl.createTexture()
    gl.activeTexture(gl.TEXTURE0 + index)
    gl.bindTexture(gl.TEXTURE_2D, map)
    gl.uniform1i(loc(name), index)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    const filter = name === 'grain' || name === 'pool' ? gl.LINEAR : gl.NEAREST
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter)
    return map
  })
  gl.activeTexture(gl.TEXTURE0)
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, grain ? sw : 1, grain ? sh : 1, 0, gl.RED, gl.UNSIGNED_BYTE, grain ?? null)
  gl.uniform1i(loc('scanned'), Number(!!grain))
  gl.activeTexture(gl.TEXTURE1)
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, 256, 256, 0, gl.RED, gl.FLOAT, field)
  gl.activeTexture(gl.TEXTURE3)
  gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, poolSize, poolSize)
  const rewet = loc('rewet')
  gl.uniform1f(loc('frame'), frame)
  const size = loc('size'), axis = loc('axis'), bank = loc('bank'), color = loc('color')
  const shape = loc('shapeId'), brush = loc('brush'), phase = loc('phase')

  return {
    draw(ctx: CanvasRenderingContext2D, stroke: Stroke, state: Spread, pool?: Uint8ClampedArray) {
      const side = ctx.canvas.width
      const radii = openingRadii(stroke.shape, state)
      gl.viewport(0, 0, side, side)
      gl.clear(gl.COLOR_BUFFER_BIT)
      gl.uniform1i(rewet, Number(!!pool))
      if (pool) {
        gl.activeTexture(gl.TEXTURE3)
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, poolSize, poolSize, gl.RGBA, gl.UNSIGNED_BYTE, pool)
      }
      gl.activeTexture(gl.TEXTURE2)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, radii.length, 1, 0, gl.RED, gl.FLOAT, radii)
      gl.uniform1f(size, side)
      gl.uniform1f(shape, shapes.indexOf(stroke.shape))
      gl.uniform2f(axis, state.nx, state.ny)
      gl.uniform2f(bank, Math.cos(stroke.direction), Math.sin(stroke.direction))
      gl.uniform3fv(color, [1, 3, 5].map(i => parseInt(stroke.tone.slice(i, i + 2), 16) / 255))
      gl.uniform4f(brush, state.center, state.major, state.minor, state.bend)
      gl.uniform4f(phase, state.opening, state.wet, state.wick, state.opacity)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
      ctx.globalCompositeOperation = 'copy'
      ctx.drawImage(surface, 0, maxSide - side, side, side, 0, 0, side, side)
    },
    lost: () => gl.isContextLost(),
    dispose() {
      maps.forEach(map => gl.deleteTexture(map))
      gl.deleteProgram(program)
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    },
  }
}
