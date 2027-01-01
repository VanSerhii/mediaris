// Лава: капли света в тёмном масле. Каждая слушает свою частоту.
in vec2 uv; out vec4 o;
vec4 field(vec2 p) {
  float s = 0., w = 0.; vec3 c = vec3(0.);
  for (int i = 0; i < 13; i++) {
    float j = float(i), f = h1(j + 1.), g = h1(j + 20.), v = spec(.02 + j / 16.); float t = uT * (.10 + .11 * f);
    vec2 at = vec2((h1(j + 40.) - .5) * 1.75 + .17 * sin(t * 2.3 + j * 2.), .72 * sin(t * 1.7 + g * 6.28)); float r = .062 + .070 * g + .085 * v * v + .02 * uBeat;
    vec2 q = p - at; q.y *= 1. - .18 * cos(t * 1.7 + g * 6.28); float k = r * r / (dot(q, q) + r * r * .22); s += k; float m = k * k; c += pal(j * .137 + .04 * uT) * m; w += m;
  }
  return vec4(c / max(w, 1e-4), s);
}
void main() {
  vec2 p = (uv - .5) * vec2(uR.x / uR.y, 1.); vec4 f = field(p); float e = .004; vec2 g = vec2(field(p + vec2(e, 0.)).w, field(p + vec2(0., e)).w) - f.w; g /= e;
  float edge = 1.02, in_ = smoothstep(edge - .05, edge + .05, f.w), deep = clamp((f.w - edge) / 2.8, 0., 1.);
  float y = uv.y; vec3 bg = mix(uC1 * .07, uC2 * .022, smoothstep(-.1, .9, y)) * (.55 + .8 * uBass) + vec3(.004, .003, .010);
  bg += f.rgb * .22 * pow(clamp(f.w / edge, 0., 1.), 2.6) * (.5 + .8 * uLoud);
  float dust = stars(p * 26. + vec2(0., -uT * .25), .10) * .35; bg += dust * mix(vec3(1.), uC3, .5);
  float bump = sqrt(1. - pow(1. - min(deep * 1.5, 1.), 2.)); vec3 n = normalize(vec3(-g / (f.w * f.w) * .075, .18 + bump));
  vec3 l = normalize(vec3(-.45, .8, .55)); float dif = .5 + .5 * dot(n, l), rim = pow(max(1. - n.z, 0.), 2.4);
  vec3 body = f.rgb * (.05 + .62 * dif * dif * dif) * (.75 + .6 * uLoud); body += f.rgb * f.rgb * .55 * deep * (.3 + uBass);
  body += mix(f.rgb, uC3, .4) * rim * 1.1; body += vec3(1.) * pow(max(dot(reflect(-l, n), vec3(0., 0., 1.)), 0.), 46.) * 1.25;
  body += uC2 * pow(max(dot(n, normalize(vec3(.5, -.85, .25))), 0.), 2.) * .6;
  o = vec4(mix(bg, body, in_), 1.);
}
