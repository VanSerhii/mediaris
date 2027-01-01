// Шёлк: сотни нитей складываются в ткань. Музыка колышет её, как ветер.
out vec3 tone; out float across; uniform float uLines, uSteps;
vec2 thread(float x, float l, float cloth) {
  float t = uT * .42 + cloth * 2.1, s = abs(x) * .62, m = spec(.03 + .55 * s + .10 * cloth), e = 1. - smoothstep(.55, 1.05, abs(x));
  float y = (.16 + .05 * cloth) * sin(x * (1.7 + .35 * cloth) + t * 1.1 + l * (1.1 + .5 * sin(t * .31))) + .085 * sin(x * 4.1 - t * 1.6 + l * 2.3 + cloth) + .035 * sin(x * 8.7 + t * 2.3 + l * 4.);
  y *= .55 + .95 * uBass * .8 + .45 * e; y += (l - .5) * (.20 + .16 * sin(t * .5 + x * 1.3) + .34 * m * e); y += .13 * m * m * e * sin(x * 21. + l * 9. + uT * 2.6);
  return vec2(x * uR.x / uR.y * .56, y + (cloth - 1.) * .05);
}
void main() {
  int id = gl_VertexID / 6, c = gl_VertexID - id * 6, line = id / int(uSteps), st = id - line * int(uSteps); float side = (c == 1 || c == 2 || c == 4) ? 1. : -1., far = (c == 2 || c == 4 || c == 5) ? 1. : 0.;
  float cloth = float(line % 3), l = float(line / 3) / (uLines / 3. - 1.), x = ((float(st) + far) / uSteps * 2. - 1.) * 1.02; vec2 p = thread(x, l, cloth), n = thread(x + .004, l, cloth) - p; n = normalize(vec2(-n.y, n.x));
  float w = 1.35 / uR.y; p += n * side * w; float m = spec(.03 + .55 * abs(x) * .62 + .10 * cloth); float fold = .25 + .75 * pow(abs(n.y), 5.);
  vec3 col = pal(cloth * .30 + l * .30 + x * .10 + uT * .018); tone = mix(col, vec3(1.), .20 * m) * fold * (.060 + .42 * m * m + .09 * uBeat) * (1. - .75 * smoothstep(.6, 1.02, abs(x))) * (.55 + .45 * sin(l * PI)); across = side; gl_Position = vec4(p.x / (uR.x / uR.y) * 2., p.y * 2., 0., 1.);
}
