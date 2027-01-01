// Ночное небо под салют и остаток прошлых огней: они гаснут и слегка оседают
in vec2 uv; out vec4 o; uniform float uKeep;
void main() {
  float k = uDt * 60., asp = uR.x / uR.y; vec2 p = (uv - .5) * vec2(asp, 1.);
  vec3 old = textureLod(uPrev, uv + vec2(0., .00045) * k, 0.).rgb; old = max(old * pow(uKeep, k) - .0006 * k, 0.);
  if (!(dot(old, old) < 1e6)) old = vec3(0.);
  o = vec4(old, 1.);
}
