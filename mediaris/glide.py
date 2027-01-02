"""Плавная громкость. Движок применяет каждое новое значение сразу, и на слух это ступенька или щелчок.
Поэтому идём к нужной громкости маленькими шагами в отдельном потоке: занятость окна звуку не мешает."""
import threading

TICK = .010    # шаг по времени
RATIO = 1.03   # за один шаг громкость меняется меньше чем на 0,8 дБ
FLOOR = 4.0    # тише этого уже не слышно: остаток проходим сразу


def nearer(now, goal):
    """Следующее значение громкости на пути к нужному."""
    if goal > now:
        return min(goal, max(now, FLOOR) * RATIO)
    if goal < now:
        return max(goal, now / RATIO) if now > FLOOR else goal
    return goal


class Glide:
    def __init__(self, write, now):
        self.write, self.now, self.goal = write, float(now), float(now)
        self.lock, self.alive = threading.Condition(), True
        self.thread = threading.Thread(target=self._run, name="volume", daemon=True)
        self.thread.start()

    def to(self, goal, at_once=False):
        with self.lock:
            self.goal = float(goal)
            if at_once:
                self.now = self.goal
                self.write(self.now)
            self.lock.notify()

    def _run(self):
        with self.lock:
            while self.alive:
                if self.now == self.goal:
                    self.lock.wait()
                    continue
                self.now = nearer(self.now, self.goal)
                self.write(self.now)
                self.lock.wait(TICK)

    def close(self):
        with self.lock:
            self.alive = False
            self.lock.notify()
        self.thread.join(1)
