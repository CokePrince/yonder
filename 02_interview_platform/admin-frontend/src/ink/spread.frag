#version 300 es
precision highp float;
precision highp sampler2D;

// GPU form of impressions.ts. All coordinates are measured on the paper,
// except p, which follows the growing contact area of the brush.
uniform sampler2D contour;
uniform sampler2D grain;
uniform sampler2D fibres;
uniform sampler2D pool;
uniform bool rewet;
uniform bool scanned;
uniform vec2 axis;
uniform vec2 bank;
uniform vec3 color;
uniform float shapeId;
uniform float size;
uniform float frame;
uniform vec4 brush;  // center, length, width, bend
uniform vec4 phase;  // opening, water, wicking, opacity
out vec4 pixel;

float smoothUnit(float x) {
  return smoothstep(0., 1., x);
}

float noiseAt(vec2 p) {
  ivec2 i = ivec2(floor(p));
  vec2 t = smoothstep(vec2(0.), vec2(1.), fract(p));
  float a = texelFetch(fibres, i & 255, 0).r;
  float b = texelFetch(fibres, (i + ivec2(1,0)) & 255, 0).r;
  float c = texelFetch(fibres, (i + ivec2(0,1)) & 255, 0).r;
  float d = texelFetch(fibres, (i + ivec2(1,1)) & 255, 0).r;
  return mix(mix(a, b, t.x), mix(c, d, t.x), t.y);
}

float ink(vec2 p) {
  if (any(lessThan(p, vec2(0.))) || any(greaterThanEqual(p, vec2(1.)))) return 0.;
  if (scanned) return -log(clamp(texture(grain, p).r + .007, .028, 1.));
  float fold = .18 * noiseAt(p * vec2(9,14)) + .06 * noiseAt(p * vec2(34,40))
             + .025 * noiseAt(p * vec2(96,103));
  float vein = p.y - .93 + .7 * p.x + fold;
  return exp(-abs(vein)*14.) + .6*exp(-abs(vein + 2.*fold)*34.);
}

void main() {
  float px = frame / size;
  vec2 paper = (vec2(gl_FragCoord.x, size - gl_FragCoord.y) / size - .5) * frame;
  float axial = (dot(paper, axis) - brush.x) / brush.y;
  vec2 normal = vec2(-axis.y, axis.x);
  float lateral = (dot(paper, normal) - brush.w * (1. - axial) * .5)
                / (brush.z * (1. - .25 * (1. - phase.x) * axial));
  vec2 p = axial * axis + lateral * normal;
  // Paper fibres stay put as the front moves the contour and the scanned wash.
  float lift = 0., load = 0.;
  if (rewet) {
    vec2 drift = vec2(noiseAt(paper*4.), noiseAt(paper*5. + 13.));
    vec4 wet = texture(pool, .5 + (paper + drift*.14) / frame);
    lift = wet.b;
    load = wet.a;
    p -= (wet.rg * 255. - 128.) / 400. + drift*(.09*lift + .045*load);
  }
  float radius = length(p);
  if (radius >= frame * .5) discard;
  int n = textureSize(contour, 0).x;
  float t = (atan(p.y, p.x) / 6.28318530718 + 1.) * float(n);
  int i = int(t);
  float d = radius - mix(texelFetch(contour, ivec2(i % n, 0), 0).r,
                         texelFetch(contour, ivec2((i+1) % n, 0), 0).r, fract(t));

  // The cellulose and paper tooth stay fixed as the pigment moves.
  vec2 f = paper * vec2(2.7, 3.4) + shapeId * vec2(13,-7);
  float fibre = noiseAt(f*6.6)*.15 + noiseAt(f*15.7)*.09;
  float flow = noiseAt(f)*.48 + noiseAt(f*2.43)*.28 + fibre;
  float tooth = noiseAt(f*14.)*.46 + noiseAt(f*36.)*.29 + fibre;
  float dust = texelFetch(fibres, ivec2(gl_FragCoord.xy) & 255, 0).r;

  float water = phase.y + .48*lift, wick = phase.z;
  float along = dot(p, bank);
  float across = dot(p, vec2(-bank.y, bank.x));
  float contact = smoothUnit((along + .62 + .65 * flow + water * .82) / 1.26);
  float a = .84 * along + .54 * across + water * (.68 + .32 * flow);
  float h = -.54 * along + .84 * across - water * (.46 - .28 * flow);
  float fan = ink(vec2(.386 + a*.301 + flow*.03, .646 + h*.407 + tooth*.012));
  float suspended = ink(vec2(.445 + a*.318 + tooth*.025, .536 + h*.44 + flow*.09));
  float pigment = 1. - exp(-.84 * fan - .19 * suspended);

  float porous = max(contact, .77*lift + .36*load) * (1. - smoothUnit(abs(d) / .46)) * (.38 + .62 * wick);
  float edge = d - porous * (.29*flow + .096*tooth + .014*dust + .085*(pigment-.65));
  float front = px*.76 + porous*(.022 + .068*abs(tooth));
  float plate = smoothUnit(.5 - edge/(2.*front));
  float deposit = exp(-abs(edge + .012)*90.)*porous;
  float bloom = exp(-abs(edge + .05)*7.)*porous;
  float fade = smoothUnit((frame*.5 - radius)/.36);
  float seep = fade * (contact*(1.02*fan + .23*suspended) + .42*deposit + bloom*(.42 + fan));
  float stain = 1. - exp(-seep * wick * (1. + .85*load));
  float value = 1.025 + .112*tooth + .098*flow - contact*(.03 + .23*pigment) - (.09 + .22*water)*deposit;
  float alpha = mix(stain, clamp(.978 + .075*flow - .32*contact + .29*pigment, 0., 1.), plate)*phase.w;
  value *= 1. + .12*lift - .26*load;
  alpha = clamp(alpha*(1. - lift*(.42 + .32*flow) + .16*load), 0., 1.);
  vec3 rgb = color*value + (19.*dust + 4.*tooth)/255.;
  pixel = vec4(clamp(rgb, 0., 1.) * alpha, alpha);
}
