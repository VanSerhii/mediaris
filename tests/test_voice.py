"""Ударения и поправки произношения: проверка без окна и без скачанных голосов."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from mediaris import say, stress
bad = n = 0
def ok(name, good, note=""):
    global bad, n
    n += 1; bad += not good
    if not good: print("✗", name, note)
for text, want in (("замОк", ("замок", 2)), ("за\u0301мок", ("замок", 1)), ("дом", ("дом", 1)), ("Тарантино", ("тарантино", 0))): got = stress.split(text); ok("разбор " + text, (got[0].lower(), got[1]) == want, got)
ok("знак", stress.put_marks("сорок замков", {"сорок": 1}) == "со\u0301рок замков")
ok("ё без знака", stress.put_marks("ёлка", {"ёлка": 2}) == "ёлка")
ok("слог один", stress.put_marks("дом", {"дом": 1}) == "дом")
text, marks = say.corrected("Включаю «Tenet» и замок", {"Tenet": "тЭнэт", "замок": "замОк"})
ok("замена", text == "Включаю «тэнэт» и замок" or text.lower() == "включаю «тэнэт» и замок", text); ok("слог", marks["замок"] == 2 and marks["тэнэт"] == 1, marks)
ok("только целое слово", say.corrected("замокший", {"замок": "замОк"})[0] == "замокший")
source = next((p for p in stress.SYSTEM if os.path.exists(p)), "")
if source:
    book = stress.Book(source)
    for word, k in (("молоко", 3),): ok("словарь " + word, book.syllable(word) == k, book.syllable(word))
else: print("eSpeak NG не установлен, словарь не проверен")
print(f"Голос: {n - bad} из {n}"); sys.exit(bool(bad))
