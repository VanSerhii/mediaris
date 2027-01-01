// Жидкость: краска с объёмом и бликами, как густые чернила под светом
in vec2 uv; out vec4 o; uniform sampler2D uLayer;
vec2 at; // край сосуда остаётся за экраном
float tall(vec2 d) { vec3 c = textureLod(uLayer, at + d, 0.).rgb; return sqrt(dot(c, vec3(.45)) + .002); }
void main() {
  at = (uv - .5) * .84 + .5; vec2 e = 2.4 / uR; vec3 c = texture(uLayer, at).rgb; vec2 g = vec2(tall(vec2(e.x, 0.)) - tall(vec2(-e.x, 0.)), tall(vec2(0., e.y)) - tall(vec2(0., -e.y)));
  vec3 n = normalize(vec3(-g * 3.4 * uR.y / 720., 1.)), l = normalize(vec3(-.45, .65, .62)); float d = max(dot(n, l), 0.), h = tall(vec2(0.));
  vec3 bg = mix(uC1 * .012, uC2 * .020, uv.y) + .002; vec3 b = c / (1. + .55 * c); b *= .35 + 1.0 * d; b += (b * .5 + .05) * pow(max(dot(reflect(-l, n), vec3(0., 0., 1.)), 0.), 26.) * smoothstep(.12, .6, h) * 1.9;
  b += b * pow(max(1. - n.z, 0.), 1.5) * 1.1; o = vec4(bg + b * 1.25, 1.);
}
