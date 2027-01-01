in vec3 tone; in float across; out vec4 o;
void main() { o = vec4(tone * (1. - across * across) * 1.5, 1.); }
