// То, что сейчас на экране, до перевода в цвета экрана: с этого начнётся смена, даже если прежняя ещё не кончилась
in vec2 uv; out vec4 o; uniform sampler2D uLayer, uGlow, uGlow2, uOld; uniform float uGlowing, uMixin;
void main() { vec3 c = texture(uLayer, uv).rgb + (texture(uGlow, uv).rgb * .55 + texture(uGlow2, uv).rgb * .60) * uGlowing; if (uMixin < 1.) c = mix(texture(uOld, uv).rgb, c, wipe(uv, uMixin)); o = vec4(c, 1.); }
