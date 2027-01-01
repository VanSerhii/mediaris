// Поле: сетка из точек. Звук расходится из середины кругами, резкость наведена на ближний гребень, остальное мягко размыто.
out vec3 tone; out float soft; uniform float uSide, uDeep;
void main() {
  float i = float(gl_VertexID), cx = mod(i, uSide), cz = floor(i / uSide), j = h1(i * .37 + 2.); vec2 g = vec2(cx / (uSide - 1.) * 2. - 1., cz / (uDeep - 1.) * 2. - 1.) * vec2(2.5, 1.9);
  float r = length(g), a = atan(g.y, g.x), t = uT * .30, v = hist(.03 + .62 * abs(fract(a / PI * .5 + uT * .012) * 2. - 1.), clamp(r * .30, 0., .95)), low = hist(.05, clamp(r * .30, 0., .95));
  float h = .11 * sin(g.x * 1.9 + t * 2.) * cos(g.y * 2.3 - t * 1.4) + .07 * sin(g.x * 3.7 - g.y * 2.1 + t * 2.7) + .50 * v * v * exp(-r * .50) + .24 * low * low * sin(r * 7.5 - uT * 1.2) * exp(-r * .40);
  vec3 p = vec3(g.x, h, g.y); p.xz = rot(.35 * sin(uT * .045) + uT * .015) * p.xz; float tilt = .50 + .10 * sin(uT * .06); p.y -= .12; p.yz = rot(tilt) * p.yz; float z = p.z + 2.05; if (z < .15) { gl_Position = vec4(9.); gl_PointSize = 1.; tone = vec3(0.); soft = 1.; return; }
  gl_Position = vec4(p.x * 1.5 / z * uR.y / uR.x * 2. * .62, p.y * 1.5 / z * 1.24, 0., 1.);
  float focus = 1.75 + .25 * sin(uT * .10), blur = abs(1. / z - 1. / focus) * 34., size = (2.1 / z + blur) * uR.y / 720.; size = clamp(size, 1.15, 46. * uR.y / 720.); gl_PointSize = size;
  float peak = clamp(h * 2.1 + .15, 0., 1.); vec3 c = mix(mix(uC1, uC2, smoothstep(.05, .50, peak)), uC3, smoothstep(.45, 1., peak)); c = mix(c, vec3(1.), .55 * smoothstep(.65, 1., peak));
  float area = 2.9 * uR.y / 720.; tone = c * (.30 + 3.0 * peak * peak + .35 * uBeat * exp(-r * 1.6)) * min(1., pow(area / size, 1.55)) * exp(-max(z - 1.6, 0.) * .55) * (.7 + .6 * j) * 1.5; soft = mix(2., .12, smoothstep(1.5, 7., size));
}
