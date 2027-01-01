in vec2 uv; out vec4 o; uniform sampler2D uVel, uDiv; uniform vec2 uCell;
void main() { vec2 x = vec2(uCell.x, 0.), y = vec2(0., uCell.y); vec2 g = .5 * vec2(textureLod(uDiv, uv + x, 0.).x - textureLod(uDiv, uv - x, 0.).x, textureLod(uDiv, uv + y, 0.).x - textureLod(uDiv, uv - y, 0.).x); o = vec4(textureLod(uVel, uv, 0.).xy - g, 0., 1.); }
