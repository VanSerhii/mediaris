// Общее для всех сцен заставки. Всё написано для Mediaris, чужих шейдеров здесь нет.
precision highp float;
precision highp sampler2D;
uniform vec2 uR;        // размер картинки
uniform float uT;       // время сцены: с музыкой идёт быстрее
uniform float uDt;      // сколько прошло с прошлого кадра
uniform float uBass, uMid, uHigh, uLoud; // 0..1
uniform float uBeat;    // вспыхивает на ударе и гаснет
uniform float uTurn;    // плавно растёт с каждым ударом
uniform vec3 uC1, uC2, uC3;
uniform sampler2D uSpec;  // спектр: строка - время, столбец - частота
uniform float uHead;      // какая строка самая свежая
uniform sampler2D uPrev;  // прошлый кадр
uniform vec4 uHit[16];    // последние удары: место, возраст, случайность

#define PI 3.14159265
float sq(float x) { return x * x; } // pow от отрицательного числа на видеокартах не определён
mat2 rot(float a) { float s = sin(a), c = cos(a); return mat2(c, -s, s, c); }
float h1(float n) { return fract(sin(n * 91.345) * 47453.5453); }
float h2(vec2 p) { p = fract(p * vec2(123.34, 345.45)); p += dot(p, p + 34.345); return fract(p.x * p.y); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * f * (f * (f * 6. - 15.) + 10.); return mix(mix(h2(i), h2(i + vec2(1, 0)), f.x), mix(h2(i + vec2(0, 1)), h2(i + vec2(1, 1)), f.x), f.y); }
float fbm(vec2 p) { float s = 0., a = .5; for (int i = 0; i < 4; i++) { s += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 3.1; a *= .5; } return s; }
const float ROWS = 128.;
float hist(float x, float age) { return textureLod(uSpec, vec2(mix(.5 / 48., 47.5 / 48., clamp(x, 0., 1.)), (uHead - age * ROWS + .5) / ROWS), 0.).r; }
float spec(float x) { return hist(x, 0.); }
// цвета песни по кругу: первый, второй, третий и снова первый
vec3 pal(float t) { t = fract(t) * 3.; vec3 a = t < 1. ? uC1 : t < 2. ? uC2 : uC3, b = t < 1. ? uC2 : t < 2. ? uC3 : uC1; float f = fract(t); return mix(a, b, f * f * (3. - 2. * f)); }
vec3 tint(vec3 c, float k) { return mix(vec3(dot(c, vec3(.3, .55, .15))), c, k); }
float stars(vec2 p, float much) { vec2 i = floor(p), f = fract(p) - .5; float r = h2(i); if (r < 1. - much) return 0.; vec2 o = vec2(h2(i + 7.), h2(i + 13.)) * .6 - .3; float d = length(f - o); return smoothstep(.09, 0., d) * (.35 + .65 * h2(i + 3.)) * (.7 + .3 * sin(uT * 3. + r * 400.)); }
// струи и всплески жидкости: одни и те же для течения и краски
void jet(int i, float asp, out vec2 at, out vec2 go, out float l) {
  float j = float(i), t = uT * (.34 + .05 * j) + j * 2.4; at = vec2(.36 * asp * sin(t * .83 + j), .33 * sin(t * 1.21 + j * 1.7)); float a = t * 1.9 + 2.2 * sin(t * .7 + j); go = vec2(cos(a), sin(a)); float s = spec(.04 + .19 * j); l = .03 + 1.5 * s * s;
}
vec2 burst(int i, float asp) { return vec2(uHit[i].x * .6 * asp, (uHit[i].y - .17) * 2.); }
// граница, по которой новая сцена проступает поверх прежней
float wipe(vec2 uv, float part) { vec2 a = vec2(uR.x / uR.y, 1.); float n = noise(uv * a * 5.) * .35 + .65 * length((uv - .5) * a); return smoothstep(n - .35, n + .05, part * 1.45 - .05); }
