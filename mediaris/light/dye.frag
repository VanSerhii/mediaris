// Краска плывёт по течению. Каждая струя слушает свою часть спектра.
in vec2 uv; out vec4 o; uniform sampler2D uVel;
void main() {
  float asp = uR.x / uR.y; vec2 p = (uv - .5) * vec2(asp, 1.), a = vec2(asp, 1.); vec2 w = textureLod(uVel, uv, 0.).xy; w = textureLod(uVel, uv - .5 * uDt * w / a, 0.).xy;
  vec3 c = textureLod(uPrev, uv - uDt * w / a, 0.).rgb * exp(-uDt * .42);
  for (int i = 0; i < 5; i++) { vec2 at, go; float l; jet(i, asp, at, go, l); vec2 q = p - at; c += pal(float(i) * .21 + uT * .02) * exp(-dot(q, q) * 420.) * l * uDt * 9.; }
  for (int i = 0; i < 3; i++) { float t = uHit[i].z; if (t < .22) { vec2 q = p - burst(i, asp); c += pal(h1(uHit[i].w) + uT * .02) * exp(-dot(q, q) * 190.) * uDt * 9.; } }
  if (!(dot(c, c) < 1e6)) c = vec3(0.);
  o = vec4(min(c, vec3(3.)), 1.);
}
