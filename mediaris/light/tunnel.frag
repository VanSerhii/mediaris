// Тоннель: стены сложены из недавнего спектра. Что прозвучало только что, рядом; что раньше, уходит вдаль.
in vec2 uv; out vec4 o;
void main() {
  vec2 p = (uv - .5) * vec2(uR.x / uR.y, 1.); p = rot(.25 * sin(uT * .13)) * p;
  vec3 c = vec3(0.); float z0 = .16;
  // изгиб: дальние кольца сдвинуты сильнее, считаем в два приближения
  vec2 q = p; float z = 0.;
  for (int i = 0; i < 4; i++) { z = z0 / max(length(q), .006); float s = min(z, 7.); q = p - vec2(sin(uT * .31 + s * .32) - sin(uT * .31), cos(uT * .24 + s * .27) - cos(uT * .24)) * .040 * s; }
  float r = length(q), a = atan(q.y, q.x) / PI; float way = z * 2.4 + uT * 1.5, side = abs(a), age = clamp(z * .060 - .01, 0., .95);
  float s = hist(.02 + .9 * abs(fract(side * 2.) * 2. - 1.) * .9, age), fog = exp(-z * .19);
  vec2 cell = vec2(a * 20., way * 2.2), id = floor(cell), f = fract(cell) - .5; float aa = clamp(fwidth(cell.y) * 1.2, .02, .5), ab = clamp(fwidth(a * 20.) * 1.2, .02, .5); if (ab > .45) ab = .05;
  float tile = smoothstep(.46, .46 - aa - .05, abs(f.y)) * smoothstep(.46, .46 - ab - .05, abs(f.x));
  float lit = pow(s, 2.6) * (.55 + .9 * h2(id + 3.)) * 2.3 + .012;
  vec3 wall = pal(way * .035 + side * .33) * lit * tile;
  wall += pal(way * .035 + side * .33 + .15) * lit * .5 * exp(-abs(f.y) * 3.) ;
  float seam = exp(-pow(abs(abs(fract(a * 2. + .5) - .5)) * 34. * max(r, .05) * 3., 1.2)); wall += pal(.3 + way * .02) * seam * (.22 + 1.1 * hist(.1, age));
  float ring = fract(way * .16); wall += pal(.6 + floor(way * .16) * .17) * (exp(-ring * 46.) + exp(-(1. - ring) * 90.)) * (.8 + 2.2 * hist(.03, age));
  c = wall * fog;
  float dust = 0.; for (float i = 0.; i < 3.; i++) { vec2 w = vec2(a * (16. + 7. * i), (way * .45 + i * 3.7) * (1. + .25 * i)); vec2 wi = floor(w); w = fract(w) - .5; float h = h2(wi + i * 17.); dust += step(.86, h) * exp(-dot(w, w) * vec2(1., 1.).x * 150.) * h; } c += dust * (.3 + 1.6 * uHigh) * fog * mix(vec3(1.), uC3, .4);
  float core = exp(-r * (15. - 5. * uBass)); c += mix(pal(uT * .03 + .1), vec3(1.), core * .55) * core * (.75 + 1.6 * uBeat + .8 * uBass);
  o = vec4(c, 1.);
}
