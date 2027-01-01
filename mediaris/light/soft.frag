// Размытие для свечения
in vec2 uv; out vec4 o; uniform sampler2D uLayer; uniform vec2 uStep; uniform float uCut;
void main() { vec3 c = texture(uLayer, uv).rgb * .2270; c += (texture(uLayer, uv + uStep * 1.3846).rgb + texture(uLayer, uv - uStep * 1.3846).rgb) * .3162; c += (texture(uLayer, uv + uStep * 3.2308).rgb + texture(uLayer, uv - uStep * 3.2308).rgb) * .0703;
  if (uCut > 0.) { float l = max(c.r, max(c.g, c.b)); c *= smoothstep(uCut, uCut + .7, l); } o = vec4(min(c, vec3(8.)), 1.); }
