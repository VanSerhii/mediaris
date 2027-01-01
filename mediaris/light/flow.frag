// Течение: скорость переносит сама себя, закручивается в вихри и получает толчки от музыки
in vec2 uv; out vec4 o; uniform sampler2D uVel; uniform vec2 uCell;
vec2 v(vec2 d) { return textureLod(uVel, uv + d * uCell, 0.).xy; }
float curl(vec2 d) { return (v(d + vec2(1., 0.)).y - v(d - vec2(1., 0.)).y) - (v(d + vec2(0., 1.)).x - v(d - vec2(0., 1.)).x); }
void main() {
  float asp = uR.x / uR.y; vec2 p = (uv - .5) * vec2(asp, 1.), a = vec2(asp, 1.);
  vec2 s = textureLod(uVel, uv - uDt * v(vec2(0.)) / a, 0.).xy * exp(-uDt * .38);
  float c = curl(vec2(0.)); vec2 g = vec2(abs(curl(vec2(0., 1.))) - abs(curl(vec2(0., -1.))), abs(curl(vec2(-1., 0.))) - abs(curl(vec2(1., 0.)))); s += g / (length(g) + 1e-4) * c * uDt * (1.1 + 1.6 * uMid);
  for (int i = 0; i < 5; i++) { vec2 at, go; float l; jet(i, asp, at, go, l); vec2 q = p - at; s += go * exp(-dot(q, q) * 260.) * l * uDt * 15.; }
  for (int i = 0; i < 3; i++) { float t = uHit[i].z; if (t < .22) { vec2 q = p - burst(i, asp); float r = length(q); s += q / (r + .02) * exp(-sq((r - .05) * 13.)) * uDt * 9. * (1. - t / .22); } }
  s *= smoothstep(0., .03, min(min(uv.x, 1. - uv.x), min(uv.y, 1. - uv.y)));
  if (!(dot(s, s) < 1e6)) s = vec2(0.); // испорченное число не должно разойтись по всему течению
  o = vec4(clamp(s, -3., 3.), 0., 1.);
}
