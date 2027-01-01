// Стекло: за рифлёным стеклом плывёт свет. Каждая грань слушает свою частоту и сдвигает картинку.
in vec2 uv; out vec4 o;
float asp;
vec3 behind(vec2 p) {
  float t = uT * .16; vec2 q = p + .16 * vec2(sin(p.y * 2.1 + t * 2.), cos(p.x * 1.7 - t * 1.6)); q += .07 * vec2(sin(q.y * 4.7 - t * 2.6), cos(q.x * 4.1 + t * 2.1));
  vec3 c = vec3(.004, .004, .010) + uC1 * .020; float e = .55 + .75 * uBass;
  vec2 a = vec2(.46 * asp * sin(t * 1.1), .20 * cos(t * 1.7)), b = vec2(.42 * asp * cos(t * .9 + 1.), .26 * sin(t * 1.3 + 2.)), d = vec2(.34 * asp * sin(t * .7 + 4.), .30 * cos(t * 1.1 + 1.));
  float ra = length(q - a), rb = length(q - b), rd = length(q - d);
  c = mix(c, uC1 * 1.15, smoothstep(.66, .05, ra) * e); c = mix(c, uC2 * 1.10, smoothstep(.60, .04, rb) * (.65 + .7 * uMid)); c = mix(c, uC3 * 1.25, smoothstep(.42, .03, rd) * (.5 + .9 * uLoud));
  c += mix(uC3, vec3(1.), .45) * smoothstep(.17 + .05 * uBeat, .0, rd) * (.35 + .9 * uBeat); // горячая середина
  c *= .72 + .28 * sin(q.x * 3.2 - q.y * 5.2 + t * 3.); return c;
}
void main() {
  asp = uR.x / uR.y; vec2 p = (uv - .5) * vec2(asp, 1.); float n = floor(17. * asp), x = (p.x / asp + .5) * n, id = floor(x), f = fract(x) * 2. - 1.;
  float s = spec(.03 + .85 * abs((id + .5) / n * 2. - 1.)), lens = f * (.45 + .55 * f * f), w = asp / n; vec2 q = vec2((id + .5) / n * asp - asp * .5, p.y);
  float push = (2.6 + 4.2 * s), lift = .22 * s * s * (mod(id, 2.) * 2. - 1.); q.y += lift * .8 + .018 * f * f; vec3 c;
  c.r = behind(q + vec2(-lens * w * push, 0.)).r; c.g = behind(q + vec2(-lens * w * (push + .55), 0.)).g; c.b = behind(q + vec2(-lens * w * (push + 1.1), 0.)).b;
  float edge = 1. - abs(f); c *= .38 + .62 * smoothstep(0., .55, edge); // грань темнеет к стыку
  c += (c * .9 + .012) * pow(max(0., 1. - abs(f + .52) * 4.2), 2.) * (.55 + 1.5 * s); c += mix(uC3, vec3(1.), .6) * pow(max(0., 1. - abs(f - .80) * 12.), 2.) * .05 * (1. + 5. * s * s);
  o = vec4(c, 1.);
}
