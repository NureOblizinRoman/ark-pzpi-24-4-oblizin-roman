"""Три методи рефакторингу на прикладах модуля розкладу годування."""

from dataclasses import dataclass
from datetime import time


# 1. Replace Array with Object
# Проблема: позиції списку приховують зміст часу та маси порції.
# До рефакторингу
def describe_before(row):
    return f"{row[0]:%H:%M} – {row[1]} г"


# Метод: замінюємо запис зі списку об'єктом з іменованими полями
# та оновлюємо звернення до елементів запису.
# Після рефакторингу
@dataclass(frozen=True)
class Feeding:
    at: time
    grams: int


def describe_after(feeding: Feeding) -> str:
    return f"{feeding.at:%H:%M} – {feeding.grams} г"


# Перевага: призначення поля видно з його назви.
# Приклади виклику: describe_before([time(8), 40])
# та describe_after(Feeding(time(8), 40)) дають однаковий рядок.


# 2. Move Method
# Проблема: екран сам виконує пошук у даних розкладу.
# Передумова обох версій: записи впорядковано за часом поточної доби.
# До рефакторингу
class ScheduleBefore:
    def __init__(self, feedings):
        self.feedings = list(feedings)


class ViewBeforeMove:
    def __init__(self, schedule):
        self.schedule = schedule

    def next_feeding(self, now):
        for feeding in self.schedule.feedings:
            if feeding.at >= now:
                return feeding
        return None


# Метод: переносимо алгоритм у розклад і змінюємо виклик на екрані.
# Після рефакторингу
class ScheduleAfter:
    def __init__(self, feedings):
        self.feedings = list(feedings)

    def next_feeding(self, now):
        for feeding in self.feedings:
            if feeding.at >= now:
                return feeding
        return None


class ViewAfterMove:
    def __init__(self, schedule):
        self.schedule = schedule

    def next_feeding(self, now):
        return self.schedule.next_feeding(now)


# Перевага: модуль сповіщень також може звернутися до розкладу
# для пошуку наступної порції. Екран делегує цей запит розкладу.


# 3. Replace Parameter with Explicit Methods
# Проблема: аргумент True або False у render(now, next_only)
# змушує читача шукати пояснення режиму в реалізації.
# До рефакторингу
class ViewBeforeSplit:
    def __init__(self, schedule):
        self.schedule = schedule

    def render(self, now, next_only):
        if next_only:
            feeding = self.schedule.next_feeding(now)
            if feeding is None:
                return "На сьогодні годувань більше немає"
            return describe_after(feeding)
        if not self.schedule.feedings:
            return "Розклад порожній"
        return "\n".join(describe_after(item) for item in self.schedule.feedings)


# Метод: створюємо окремий метод для кожного режиму,
# переносимо відповідні гілки й оновлюємо місця виклику.
# Після рефакторингу
class ViewAfterSplit:
    def __init__(self, schedule):
        self.schedule = schedule

    def render_next(self, now):
        feeding = self.schedule.next_feeding(now)
        if feeding is None:
            return "На сьогодні годувань більше немає"
        return describe_after(feeding)

    def render_day(self):
        if not self.schedule.feedings:
            return "Розклад порожній"
        return "\n".join(describe_after(item) for item in self.schedule.feedings)


# Перевага: назви render_next(now) та render_day() пояснюють режим.
# Час передається лише в операцію пошуку наступного годування.


def verify_examples():
    """Порівнює обидві версії для кожної хвилини доби."""
    for feedings in ([], [Feeding(time(8), 40), Feeding(time(18, 30), 60)]):
        schedule_before = ScheduleBefore(feedings)
        schedule_after = ScheduleAfter(feedings)
        before_move = ViewBeforeMove(schedule_before)
        after_move = ViewAfterMove(schedule_after)
        before_split = ViewBeforeSplit(schedule_after)
        after_split = ViewAfterSplit(schedule_after)
        for feeding in feedings:
            assert describe_before([feeding.at, feeding.grams]) == describe_after(feeding)
        for minute in range(24 * 60):
            now = time(*divmod(minute, 60))
            assert before_move.next_feeding(now) == after_move.next_feeding(now)
            assert before_split.render(now, True) == after_split.render_next(now)
            assert before_split.render(now, False) == after_split.render_day()
    assert ScheduleAfter([Feeding(time(8), 40)]).next_feeding(time(8)).grams == 40
    print("Усі три пари прикладів пройшли перевірку.")


if __name__ == "__main__":
    verify_examples()
