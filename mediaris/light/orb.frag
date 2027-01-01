// Сфера: жидкий металл. Басы раздувают её, верхние частоты гонят мелкую рябь, вокруг - корона из спектра.
in vec2 uv; out vec4 o;
float shape(vec3 p) {
  float r = length(p); vec3 n = p / max(r, .001); float t = uT * .8;
  float big = sin(n.x * 2.6 + t) * sin(n.y * 2.9 - t * .7) * sin(n.z * 2.4 + t * .5);
  float mid = sin(n.x * 6.1 - t * 1.3 + 2. * n.y) * sin(n.y * 6.7 + t) * sin(n.z * 5.8 - t * .8);
  float fine = sin(n.x * 15. + t * 2.1) * sin(n.y * 16. - t * 1.7) * sin(n.z * 14. + t * 1.9);
  return r - 1. - big * (.07 + .24 * uBass) - mid * (.02 + .13 * uMid) - fine * (.004 + .035 * uHigh) - .07 * uBeat;
}
vec3 room(vec3 d) { // освещение студии: мягкие панели цветов песни
  float a = atan(d.x, d.z) / PI; vec3 c = mix(uC1 * .03, uC2 * .12, smoothstep(-.6, .9, d.y));
  c += uC1 * 2.6 * smoothstep(.55, .95, sin(a * PI * 2. + 1. + uT * .15)) * smoothstep(-.5, .3, d.y) * smoothstep(1., .35, d.y);
  c += uC3 * 2.2 * smoothstep(.72, .98, sin(a * PI * 3. - uT * .11)) * smoothstep(.45, -.2, d.y) * smoothstep(-.95, -.35, d.y);
  c += vec3(1.5) * smoothstep(.86, .97, d.y) + uC2 * .9 * exp(-abs(d.y + .05) * 20.); return c;
}
void main() {
  vec2 p = (uv - .5) * vec2(uR.x / uR.y, 1.); float r = length(p), a = atan(p.x, p.y) / PI, side = abs(a);
  vec3 c = mix(uC2 * .055, uC1 * .012, smoothstep(0., .9, r)) + uC2 * .30 * exp(-r * 4.6) * (.5 + .9 * uBass);
  float n = 96.; float k = (floor(side * n) + .5) / n, v = spec(.02 + .86 * k); float wide = smoothstep(.42, .30, abs(fract(side * n) - .5) * (1. + .0 * r));
  float in_ = .375, len = .012 + .185 * v * v; float ray = smoothstep(in_ - .004, in_, r) * smoothstep(in_ + len + .003, in_ + len, r) * wide; c += pal(k * .5 + uT * .02) * ray * (.35 + 2.0 * v);
  c += pal(k * .5 + .5) * exp(-abs(r - in_ + .010) * 420.) * (.5 + 1.1 * uBeat);
  c += stars(rot(uT * .012) * p * 34., .09) * .45 * smoothstep(.35, .6, r);
  vec3 ro = vec3(0., 0., -3.9), d = normalize(vec3(p, 1.28)); float b = dot(ro, d), disc = b * b - dot(ro, ro) + 1.9 * 1.9;
  if (disc > 0.) {
    mat2 m1 = rot(uT * .21), m2 = rot(.35 * sin(uT * .17)); float s = -b - sqrt(disc), e = 1., end = -b + sqrt(disc), near = 9.; vec3 q = ro;
    for (int i = 0; i < 44; i++) { q = ro + d * s; q.xz = m1 * q.xz; q.yz = m2 * q.yz; e = shape(q); near = min(near, e); if (e < .002 || s > end) break; s += e * .62; }
    if (e < .02) {
      vec2 h = vec2(.006, -.006); vec3 nn = normalize(h.xyy * shape(q + h.xyy) + h.yyx * shape(q + h.yyx) + h.yxy * shape(q + h.yxy) + h.xxx * shape(q + h.xxx));
      nn.yz = transpose(m2) * nn.yz; nn.xz = transpose(m1) * nn.xz; float f = pow(max(1. - max(dot(-d, nn), 0.), 0.), 4.);
      vec3 w = reflect(d, nn), g = room(w); vec3 base = pal(.12 + nn.y * .22 + .1 * uT * .2);
      c = g * mix(base * .9 + .12, vec3(1.), f) + base * .05 + pal(.7 + uT * .02) * f * (1.1 + 1.6 * uBeat);
      c += vec3(1.) * pow(max(dot(w, normalize(vec3(-.5, .75, -.45))), 0.), 90.) * 3.;
    } else c += uC2 * exp(-near * 16.) * .5;
  }
  o = vec4(c, 1.);
}
