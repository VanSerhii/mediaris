// Галактика: десятки тысяч звёзд в рукавах. Ядро дышит басом, рукава вспыхивают каждый на своей частоте.
out vec3 tone; out float soft; uniform float uCount;
void main() {
  float i = float(gl_VertexID), u = h1(i * .731 + .17), v = h1(i * 1.37 + 5.1), w = h1(i * 2.11 + 9.7), q = h1(i * .377 + 3.3);
  bool core = q < .20, haze = q > .93; float r = core ? .30 * pow(u, 1.5) : .12 + 1.75 * pow(u, .78); float arm = floor(v * 4.) * PI * .5;
  float spread = (core ? 6.28 : .62) * (w - .5) * (core ? 1. : 1.25 - .42 * r), a = (core ? v * 6.28 : arm + 2.35 * log(r * 3. + .35)) + spread * (haze ? 2.6 : 1.) - uT * .16 / (.35 + r) * .8;
  float s = spec(clamp(r * .47, 0., .95)), lift = (h1(i * 3.7) + h1(i * 5.3) - 1.) * (core ? .17 * smoothstep(0., .12, r) * (1. - r * 2.2) : .030 + .02 * r);
  r *= 1. + .05 * uBass * exp(-r * 2.) + .035 * s * (w - .3); vec3 p = vec3(cos(a) * r, lift + .07 * s * (v - .5) * r, sin(a) * r);
  for (int k = 0; k < 4; k++) { float age = uHit[k].z; float front = age * 1.15; p.y += .075 * exp(-sq((r - front) * 8.)) * exp(-age * 1.7) * (age < 5. ? 1. : 0.); }
  p.yz = rot(-.80 - .26 * sin(uT * .07)) * p.yz; p.xy = rot(.28 * sin(uT * .05)) * p.xy; float z = p.z + 1.95;
  gl_Position = z < .12 ? vec4(9.) : vec4(p.x * 1.42 / z * uR.y / uR.x * 2. * .5, p.y * 1.42 / z, 0., 1.); float near = 1. / z;
  float size = (haze ? 64. : core ? 2.2 : 1.7 + 3.2 * pow(w, 9.)) * near * uR.y / 620.; gl_PointSize = clamp(size, 1., 150.);
  vec3 hot = mix(vec3(1., .86, .62), uC3, .25), c = core ? hot : mix(mix(hot, uC1, smoothstep(.1, .55, r)), uC2, smoothstep(.55, 1.5, r)); c = mix(c, vec3(1.), .25 * pow(w, 6.));
  float bright = (core ? .42 + .75 * uBass : .42 + 2.6 * s * s + 1.4 * pow(w, 9.)) * (haze ? .015 : 1.) * min(1., size * size); tone = c * bright * 1.7 * (.75 + .5 * sin(uT * 2. + i)) * 1.15; soft = haze ? 1.6 : 2.4;
}
