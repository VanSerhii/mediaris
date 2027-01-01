// Сборка: свечение, плёночные тона, мягкий уход в темноту по краям, плавная смена сцен
in vec2 uv; out vec4 o; uniform sampler2D uLayer, uGlow, uGlow2, uOld; uniform float uMixin, uShow, uGlowing;
void main() {
  vec3 c = texture(uLayer, uv).rgb + (texture(uGlow, uv).rgb * .55 + texture(uGlow2, uv).rgb * .60) * uGlowing;
  if (uMixin < 1.) { float n = noise(uv * vec2(uR.x / uR.y, 1.) * 5.) * .35 + .65 * length((uv - .5) * vec2(uR.x / uR.y, 1.)); float k = smoothstep(n - .35, n + .05, uMixin * 1.45 - .05); c = mix(texture(uOld, uv).rgb, c, k); }
  c *= 1.12; c = (c * (2.51 * c + .03)) / (c * (2.43 * c + .59) + .14); c = pow(clamp(c, 0., 1.), vec3(1. / 1.9));
  vec2 v = uv - .5; c *= 1. - .42 * smoothstep(.28, .82, length(v * vec2(1.05, .95))); c += (h2(gl_FragCoord.xy + fract(uT) * 91.) - .5) / 190.; o = vec4(c * uShow, 1.);
}
