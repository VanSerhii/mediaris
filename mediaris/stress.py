"""Ударения для русской речи: читаем словарь eSpeak NG. Запись словаря: длина, слово, номер ударного слога."""
import re
import struct
import unicodedata

FIRST, LAST = 0x430, 0x451  # а - ё
PAIRS = (0x010c, 0x010e, 0x0113, 0x0301, 0x030f, 0x060e, 0x0611, 0x0903, 0x0b01, 0x0b0f, 0x0c01, 0x0c09, 0x0e01, 0x0e06, 0x0e09, 0x0e0e, 0x0e0f, 0x0e1c, 0x0f03, 0x0f11, 0x0f12, 0x100f,
         0x1011, 0x1101, 0x1106, 0x1109, 0x110f, 0x1213, 0x1220)  # частые пары букв: так eSpeak сжимает русские слова
VOWELS = "аеёиоуыэюя"
MARK = "\u0301"
ALIKE = str.maketrans("aeopcyxAEOPCTHKMBX", "аеорсухАЕОРСТНКМВХ")  # латинские двойники русских букв


def pack(word):
    """Русское слово, как его хранит словарь: по шесть бит на букву. -> (байты, признак сжатия с длиной)"""
    codes = [ord(c) - FIRST + 1 for c in word]
    if not codes or not all(1 <= c <= LAST - FIRST + 1 for c in codes):
        return None, 0
    out, acc, bits, i = bytearray(), 0, 0, 0
    while i < len(codes):
        c = codes[i]
        pair = c | (codes[i + 1] << 8 if i + 1 < len(codes) else 0)
        i += 1
        if pair in PAIRS:
            c, i = PAIRS.index(pair) + LAST - FIRST + 2, i + 1
        acc, bits = (acc << 6) + (c & 63), bits + 6
        if bits >= 8:
            bits -= 8
            out.append(acc >> bits & 255)
    if bits:
        out.append(acc << (8 - bits) & 255)
    return bytes(out), len(out) | 0x40


def slot(word, code):
    """Номер ячейки словаря. eSpeak считает его по сжатому слову вместе с хвостом исходного: сжатие идёт в том же буфере."""
    value = count = 0
    for c in code + word.encode()[len(code):]:
        if not c:
            break
        value = value * 8 + c
        value = (value & 0x3ff) ^ (value >> 8)
        count += 1
    return (value + count) & 0x3ff


def split(text):
    """«за́мок», «зАмок», «замо'к» -> (замок, номер ударного слога). 0 - ударение не указано."""
    text = re.sub(r"[`'’´]", MARK, unicodedata.normalize("NFC", unicodedata.normalize("NFD", text.strip()).translate(ALIKE)))
    at = text.find(MARK)
    if at < 0 and len(text) > 1:  # заглавная гласная внутри слова тоже ударение: «замОк»
        big = [i for i, c in enumerate(text) if c.isupper() and c.lower() in VOWELS and (i or not text[1:].islower())]
        at = big[-1] + 1 if len(big) == 1 else at
    word = text.replace(MARK, "").lower()
    if at < 0:
        yo = word.find("ё")
        if yo >= 0:
            at = yo + 1
        elif sum(c in VOWELS for c in word) == 1:
            return word, 1
    return word, sum(c in VOWELS for c in text[:at].lower()) if at > 0 else 0


# слова, в которых словарь ошибается или у которых два ударения, а в кино и музыке нужно именно такое
OWN = {"сорок": 1, "часа": 2, "судьбы": 2, "азкабана": 3, "бодров": 2, "козырьки": 3, "кэмерон": 1, "дауни": 1, "лунтик": 1, "фиксики": 1, "шоушенка": 1, "квентин": 1, "йоханссон": 1, "тарантино": 3,
       "медиарис": 3, "джеллифин": 3, "плексе": 1, "лампаке": 2, "лампе": 1}
SYSTEM = ("/usr/lib/x86_64-linux-gnu/espeak-ng-data/ru_dict", "/usr/share/espeak-ng-data/ru_dict", "/usr/lib/aarch64-linux-gnu/espeak-ng-data/ru_dict")


class Book:
    """Словарь ударений для чтения: 800 тысяч слов и форм."""

    def __init__(self, path):
        with open(path, "rb") as f:
            self.data = f.read()
        count, rules = struct.unpack_from("<ii", self.data)
        if count != 1024 or not 8 < rules <= len(self.data):
            raise ValueError("ru_dict")
        self.starts, p = [], 8
        for _i in range(1024):
            self.starts.append(p)
            while self.data[p]:
                p += self.data[p]
            p += 1

    def syllable(self, word):
        """Номер ударного слога или 0, если слова нет."""
        code, size = pack(word)
        if not code:
            return 0
        data, p = self.data, self.starts[slot(word, code)]
        while data[p]:
            end = p + data[p]
            if data[p + 1] == size | 0x80 and data[p + 2:p + 2 + len(code)] == code:
                flags = data[p + 2 + len(code):end]
                if len(flags) == 1 and 0x41 <= flags[0] <= 0x47:  # только ударение, без особых условий
                    return flags[0] - 0x40
            p = end
        return 0


def put_marks(text, words, book=None):
    """Ставит знак ударения над гласной: для голосов, которые его понимают."""
    def one(found):
        word = found[0]
        low = word.lower()
        if "ё" in low or sum(c in VOWELS for c in low) < 2:
            return word
        n = words.get(low) or (book.syllable(low) if book else 0)
        for i, c in enumerate(low):
            n -= c in VOWELS
            if c in VOWELS and n == 0:
                return word[:i + 1] + MARK + word[i + 1:]
        return word
    return re.sub(r"[А-Яа-яЁё]+(?!\u0301)", one, text)
