// Давление: жидкость не сжимается, поэтому толчок в одном месте расходится по всей картине
in vec2 uv; out vec4 o; uniform sampler2D uVel, uDiv; uniform vec2 uCell;
void main() { vec2 x = vec2(uCell.x, 0.), y = vec2(0., uCell.y); o = vec4((textureLod(uVel, uv + x, 0.).x + textureLod(uVel, uv - x, 0.).x + textureLod(uVel, uv + y, 0.).x + textureLod(uVel, uv - y, 0.).x - textureLod(uDiv, uv, 0.).x) * .25); }
