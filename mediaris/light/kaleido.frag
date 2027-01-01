// Калейдоскоп: прошлый кадр всё время уходит вглубь и сворачивается, а музыка рисует новые узоры у края.
in vec2 uv; out vec4 o;
float line(float d, float w) { float x = d / w; return 2.2 / (1. + x * x); }
void main() {
  float asp = uR.x / uR.y; vec2 p = (uv - .5) * vec2(asp, 1.); float r = length(p), a = atan(p.y, p.x), k = uDt * 60.;
  float n = 6. + 2. * floor(mod(uTurn * .0625, 3.)), sector = PI / n;
  float spin = uT * .10; float f = mod(a + spin, 2. * sector); f = abs(f - sector); vec2 q = vec2(cos(f), sin(f)) * r;
  // откуда берём прошлое: чуть ближе к середине, с поворотом и лёгкой волной
  float pull = 1. - (.0085 + .018 * uBass) * k; vec2 b = rot((.0035 + .006 * sin(uT * .23)) * k) * p * pull;
  b += .0016 * k * vec2(sin(p.y * 13. + uT), cos(p.x * 13. - uT)); vec2 at = b / vec2(asp, 1.) + .5;
  vec3 old = textureLod(uPrev, at, 0.).rgb; old = max(old - .0035 * k, 0.) * pow(.93, k) * smoothstep(.0, .01, min(min(at.x, 1. - at.x), min(at.y, 1. - at.y)) + .01);
  old = mix(old, old.gbr, .0035 * k);
  vec3 c = vec3(0.); float x = f / sector;
  for (int i = 0; i < 4; i++) {
    float j = float(i), s = spec(.04 + .22 * j + .2 * x), rad = .07 + .115 * j + .13 * s + .018 * sin(x * PI * (2. + j) + uT * (.7 + .2 * j));
    c += pal(j * .21 + x * .18 + uT * .03) * line(r - rad, .0022 + .0022 * s) * (.05 + 1.1 * s * s);
  }
  for (int i = 0; i < 3; i++) { // лепестки: дуги, пересечённые зеркалами
    float j = float(i), s = spec(.10 + .24 * j); vec2 e = vec2(.16 + .15 * j, 0.) + .03 * vec2(sin(uT * (.4 + .1 * j)), cos(uT * .37)); float l = abs(length((q - e) * vec2(1., 1.9 + .5 * sin(uT * .2 + j))) - (.05 + .05 * s));
    c += pal(j * .3 + .1 + uT * .025) * (line(l, .0034) * .9 + exp(-l * 60.) * .22) * (.08 + 1.5 * s * s);
  }
  vec2 g = vec2(.30 + .10 * sin(uT * .5), .05 + .05 * sin(uT * .8)); float m = spec(.3);
  c += pal(.55 + uT * .05) * line(length(q - g) - (.02 + .07 * m), .0016) * (.06 + 1.3 * m * m);
  float ring = .36 + .05 * sin(uT * .3); vec2 gem = q - vec2(ring * cos(sector * .5), ring * sin(sector * .5)); gem = abs(rot(uT * .5) * gem); float cut = gem.x + gem.y - (.022 + .05 * uMid);
  c += pal(.8 + uT * .03) * (line(cut, .0024) + smoothstep(.004, -.03, cut) * .8) * (.12 + 1.4 * uMid * uMid);
  c += pal(.15 - uT * .04) * line(dot(q - vec2(.21 + .1 * uMid, 0.), vec2(cos(uT * .31), sin(uT * .31))), .0008) * smoothstep(.55, .2, r) * (.03 + .5 * uHigh);
  c += pal(uT * .08) * exp(-r * r * (900. - 420. * uBass)) * (.25 + 1.6 * uBeat);
  c += vec3(1.) * step(.9975, h2(floor(q * 130.) + floor(uT * 9.))) * uHigh * 2.2 * smoothstep(.05, .4, r);
  if (!(dot(old, old) < 1e6)) old = vec3(0.);
  o = vec4(min(old + c * k * .085, vec3(3.)), 1.);
}
