// Фон под точечные сцены: туманность и далёкие звёзды
in vec2 uv; out vec4 o; uniform float uKind; uniform sampler2D uLayer;
void main() {
  float asp = uR.x / uR.y; vec2 p = (uv - .5) * vec2(asp, 1.); vec3 c;
  if (uKind < .5) { // космос
    vec2 q = rot(uT * .006) * p; float f = fbm(q * 2.2 + vec2(uT * .012, 0.)), g = fbm(q * 3.6 + f * 1.7 - uT * .010); c = vec3(.003, .003, .010);
    c += uC1 * .07 * smoothstep(.40, .85, f) * (.5 + .9 * uBass) + uC2 * .06 * smoothstep(.45, .9, g) * (.5 + .9 * uMid); c *= 1. - .6 * smoothstep(.5, .7, fbm(q * 5. + 9.));
    c += stars(q * 38., .12) * .55 + stars(q * 80. + 9., .08) * .25; c += texture(uLayer, uv).rgb;
  } else c = texture(uLayer, uv).rgb; // шёлк: фон рисует он сам
  o = vec4(c, 1.);
}
