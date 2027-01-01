// Точка: в резкости - искра, вне резкости - ровный кружок, как у объектива
in vec3 tone; in float soft; out vec4 o;
void main() { vec2 p = gl_PointCoord * 2. - 1.; float d = dot(p, p); if (d > 1.) discard; o = vec4(tone * exp(-d * soft * 1.4) * smoothstep(1., .72, d), 1.); }
