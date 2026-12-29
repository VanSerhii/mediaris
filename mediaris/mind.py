"""Понимание: фраза на обычном языке -> действие. Без сети и моделей, поэтому отвечает сразу. Чего не понял, может разобрать brain.py."""
import difflib
import re
import unicodedata
from functools import lru_cache
from dataclasses import dataclass, field

from . import advise, base, taste
from .base import fold

NUMBERS = {w: n for n, words in {
    0: "ноль нуль zero", 1: "один одну одна первый первую первое первая перший першу one first eins erste pierwszy primero premier primo primeiro", 2: "два две второй вторую второе вторая другий другу two second zwei zweite drugi segundo deuxieme secondo",
    3: "три третий третью третье третья третій third three drei dritte trzeci tercero troisieme terzo terceiro", 4: "четыре четвертый четвертую четвертое чотири four fourth vier cztery cuatro quatre quattro quatro",
    5: "пять пятый пятую пятое п'ять five fifth funf piec cinco cinq cinque", 6: "шесть шестой шестую шість six sechs", 7: "семь седьмой сім seven sieben", 8: "восемь восьмой вісім eight acht", 9: "девять девятый дев'ять nine neun",
    10: "десять ten zehn dziesiec diez dix dieci dez", 11: "одиннадцать", 12: "двенадцать", 15: "пятнадцать fifteen п'ятнадцять", 20: "двадцать двадцять twenty zwanzig veinte vingt venti vinte", 30: "тридцать тридцять thirty dreissig treinta trente trenta trinta",
    40: "сорок forty", 45: "сорокпять", 50: "пятьдесят п'ятдесят fifty", 60: "шестьдесят sixty", 70: "семьдесят seventy", 80: "восемьдесят eighty", 90: "девяносто ninety", 100: "сто hundred hundert cien cent cento"}.items() for w in words.split()}
LAST = re.compile(r"\bпоследн|\bостанн|\blast\b|letzte|ostatni|ultimo|dernier")


@dataclass
class Act:
    name: str
    text: str = ""
    n: float = None
    wish: object = None
    kind: str = ""
    keys: list = field(default_factory=list)


def tidy(text):
    low = fold(re.sub(r"[«»„“”\"().,!?;…¿¡]+", " ", text or "")).replace("ł", "l").replace("ß", "ss").replace("’", "'")
    low = re.sub(r"[à-öø-ÿā-ž]", lambda m: unicodedata.normalize("NFD", m[0])[0], low)
    low = re.sub(r"\b(?:пожалуйста|будь ласка|будь добра?|please|bitte|prosz[eę]|por favor|s'il te plait|s'il vous plait|per favore|медиарис|mediaris|слушай|а ну|ну|давай-ка|ка)\b", " ", low)
    return re.sub(r"\s+", " ", low).strip()


def number(low):
    """Первое число во фразе, цифрами или словами: «двадцать пять» -> 25."""
    found = re.search(r"\d+", low)
    if found:
        return int(found[0])
    total = None
    for w in low.split():
        if w in NUMBERS:
            total = (total or 0) + NUMBERS[w] if total is None or total >= 20 and NUMBERS[w] < 10 else total
        elif total is not None:
            break
    return total


def seconds(low):
    """«полчаса», «полторы минуты», «1 час 20 минут», «30 секунд» -> секунды."""
    if re.search(r"полчаса|пол часа|півгодини|half an hour|halben? stunde|pol godziny|media hora|demi-heure|mezz'?ora|meia hora", low):
        return 1800
    if re.search(r"полтора часа|півтори години", low):
        return 5400
    if re.search(r"полминуты|півхвилини|half a minute", low):
        return 30
    total = 0
    for part, unit in ((r"час|годин|hour|stund|godzin|hora|heure|ora\b|ore\b", 3600), (r"минут|мин\b|хвилин|minut|min\b", 60), (r"секунд|сек\b|second|sekund|segund|seconde", 1)):
        for m in re.finditer(r"([\w' ]*?)\b(?:%s)" % part, low):
            words = m[1].split()[-2:]
            total += (number(" ".join(words)) or 1) * unit
    return total


def R(text):
    return re.compile(text)


# порядок важен: частное раньше общего
RULES = [
    ("hush", R(r"^(?:хватит|замолчи|молчи|тихо|тише ты|спасибо хватит|все спасибо|отмена|ничего|закройся|досить|замовкни|stop talking|shut up|never mind|cancel|sei still|genug|cicho|callate|tais-toi|basta|silencio)$")),
    ("thanks", R(r"^(?:большое )?(?:спасибо|благодарю|дякую|thanks|thank you|danke|dziekuje|gracias|merci|grazie|obrigad\w)")),
    ("hello", R(r"^(?:привет|здравствуй\w*|добрый (?:день|вечер)|доброе утро|вітаю|привіт|hello|hi|hey|hallo|guten (?:tag|abend)|czesc|dzien dobry|hola|bonjour|bonsoir|ciao|salve|ola)$")),
    ("help", R(r"что ты умеешь|что (?:можно|я могу) (?:сказать|спросить)|какие команды|^помощь$|^помоги$|що ти вмієш|what can (?:you|i)|^help$|was kannst du|co potrafisz|que puedes|que sais-tu|cosa sai fare|o que voce (?:sabe|faz)")),
    ("time", R(r"котор(?:ый|ого) час|сколько времени$|сколько сейчас времени|котра година|what time is it|wie spat|ktora godzina|que hora|quelle heure|che ora|que horas")),
    ("date", R(r"какое сегодня число|какой сегодня день|яке сьогодні число|what(?:'s| is) (?:the date|today)|welcher tag|jaki dzis dzien|que dia es|quel jour|che giorno|que dia e hoje")),
    ("sleep", R(r"(?:выключ\w*|останов\w*|заснуть|засну|вимкн\w*|зупин\w*|turn off|stop|sleep|ausschalten|wylacz|apaga|eteins|spegni|desliga)\b.*\b(?:через|in|za|en|dans|tra|em)\b.*(?:час|мин|годин|хв|hour|min|stund|godz|hora|heure|\bor)|таймер сна|таймер сну|sleep timer|schlaftimer")),
    ("sleep", R(r"^(?:in|nach) .*(?:stunde|minute)\w* (?:ausschalten|ausmachen|anhalten|stoppen)")),
    ("nosleep", R(r"(?:отмени|убери|выключи|скасуй) таймер|cancel (?:the )?(?:sleep )?timer")),
    ("mute", R(r"выключи звук|без звука|заглуши|вимкни звук|^mute|turn off (?:the )?sound|ton aus|stumm|wycisz|silencia|sin sonido|coupe le son|togli l'audio|sem som")),
    ("unmute", R(r"включи звук|верни звук|увімкни звук|unmute|sound on|ton an|wlacz dzwiek|activa el sonido|remets le son|rimetti l'audio")),
    ("volume", R(r"громкост\w*|гучніст\w*|\bзвук (?:на|\d)|volume (?:to )?\d|lautstarke|glosnosc|volumen|volume")),
    ("louder", R(r"громче|погромче|прибав\w* (?:звук|громк)|гучніше|голосніше|louder|volume up|turn it up|lauter|glosniej|mas alto|sube el volumen|plus fort|piu forte|alza il volume|mais alto|aumenta")),
    ("quieter", R(r"тише|потише|убав\w* (?:звук|громк)|сделай тихо|quieter|volume down|turn it down|leiser|ciszej|mas bajo|baja el volumen|moins fort|piu piano|abbassa|mais baixo")),
    ("subs_off", R(r"(?:выключи|убери|без|вимкни|прибери|turn off|no|ohne|wylacz|quita|sin|enleve|sans|togli|senza|tira|sem)\b.*(?:субтитр|subtitle|untertitel|napis|subtitul|sous-titre|sottotitol|legenda)")),
    ("subs", R(r"субтитр|subtitle|untertitel|napisy|subtitul|sous-titre|sottotitol|legenda")),
    ("audio", R(r"(?:друг\w+|следующ\w+|смени|поменяй|інш\w+|зміни|other|next|change|andere|inna|otr[ao]|autre|altr[ao]|outr[ao]) (?:озвучк|звуков\w+ дорожк|дорожк|язык|перевод|доріжк|мов|audio|language|tonspur|sprache|sciezk|idioma|langue|traccia|lingua)|(?:озвучк|перевод|audio)\w* (?:друг|інш|next)")),
    ("restart", R(r"(?:с|сначала|з) ?(?:самого )?(?:начала|початку)|^сначала$|from the (?:start|beginning)|start over|von vorne|von anfang|od poczatku|desde el principio|depuis le debut|dall'inizio|do (?:inicio|comeco)")),
    ("seek_back", R(r"(?:назад|отмотай|перемотай назад|вернись|back|rewind|zuruck|cofnij|atras|retroced\w*|recule|indietro|volta|tras)\b.*(?:\d|секунд|минут|мин|час|хвилин|годин|second|minut|hour|sekund|segund|heure|stund|half)")),
    ("seek", R(r"(?:впер[её]д|перемотай|промотай|вперед|пропусти|перемотай|forward|skip|vorspulen|vor|przewin|do przodu|adelant\w*|avance\w*|avanti|avanc\w*|para a frente)\b.*(?:\d|секунд|минут|мин|час|хвилин|годин|second|minut|hour|sekund|segund|heure|stund|half)")),
    ("seek", R(r"(?:minute|sekunde|stunde)\w* (?:vorspulen|vor|weiter)$")),
    ("seek_back", R(r"(?:minute|sekunde|stunde)\w* (?:zuruck\w*)$")),
    ("skip_intro", R(r"пропусти (?:заставк|титр|вступлен|интро)|пропусти заставку|skip (?:the )?(?:intro|credits|recap)|vorspann|pomin czolowke|salta (?:la )?intro|passe l'intro|sigla|pula(?:r)? abertura")),
    ("full", R(r"(?:на )?(?:весь|полн\w+|повн\w+) (?:экран|екран)|full ?screen|vollbild|pelny ekran|pantalla completa|plein ecran|schermo intero|tela cheia")),
    ("small", R(r"(?:сверни|выйди из полно|убери с (?:полного )?экран|згорни)|exit full|minimi[sz]e|kleiner machen")),
    ("faster", R(r"(?:играй |показывай )?быстрее|ускор|швидше|faster|speed up|schneller|szybciej|mas rapido|plus vite|piu veloce|mais rapido")),
    ("slower", R(r"медленнее|замедл|повільніше|slower|slow down|langsamer|wolniej|mas lento|plus lent|piu lento|mais devagar")),
    ("speed", R(r"(?:обычн|нормальн|звичайн|normal)\w* (?:скорост|швидк|speed)|скорость \d")),
    ("now_who", R(r"кто (?:это )?(?:поет|играет сейчас|исполняет)|чья (?:это )?песня|что (?:это )?за (?:песн|музык|трек|исполнител)|как называется (?:эта )?(?:песн|композиц)|хто співає|що (?:це )?за пісн|what(?:'s| is) this song|who(?:'s| is) singing|welches lied|co to za piosenk|que cancion|quelle chanson|che canzone|que musica")),
    ("left", R(r"сколько (?:еще )?(?:осталось|до конца)|когда (?:он |фильм |серия )?(?:закончится|кончится)|скільки залишилося|how (?:much|long) (?:is )?left|when does it end|wie lange noch|ile zostalo|cuanto (?:falta|queda)|combien de temps reste|quanto manca|quanto falta")),
    ("record_stop", R(r"(?:останови|закончи|прекрати|зупини|stop) (?:запись|запис|recording)")),
    ("record", R(r"^(?:запиши|записывай|начни запись|запиши (?:это|канал|передачу)|record|nimm auf|nagraj|graba|enregistre|registra|grava)\b")),
    ("love", R(r"(?:добавь|сохрани|додай|в) (?:это |его |песню |канал |станцию )*(?:в )?(?:любим|избран|улюблен)|add (?:this |it )?to favou?rites|zu favoriten|do ulubionych|a favoritos|aux favoris|ai preferiti|aos favoritos")),
    ("later", R(r"(?:добавь|запомни|отложи|додай) .*(?:список|на потом|позже|буду смотреть)|(?:add|save) .*(?:list|later)|посмотрю (?:потом|позже)")),
    ("remind_when", R(r"^(?:а )?(?:когда|во сколько|коли|о котрій|when(?:'s| is| does)?|wann|kiedy|cuando|quand|quando|a que hora)\b(?: (?:будет|будут|начн\w+|покажут|показывают|идет|буде|почн\w+|is|starts?|kommt|jest|es|passe|inizia|comeca))*\s*(.*)$")),
    ("on_air", R(r"^(?:а )?(?:что|чего|що|what(?:'s| is)?|was|co|que|qu'est-ce qui|cosa|o que)\b.*?\b(?:идет|покажут|показывают|показують|іде|йде|on|lauft|leci|dan|passe|danno|passa)\b.*?\b(?:на|по|on|auf|na|en|sur|su)\s+(?!now\b|тв\b|телевизор|телевізор|tv\b|вечер)(?:канале |каналу |каналі |channel |kanal |canal )?(.+)$")),
    ("on_air", R(r"^(?:а )?(?:что|що)(?: там)?(?: сейчас| зараз| сегодня)? (?:на|по) (?!тв\b|телевизор|вечер|главн)(?:канале |каналу |каналі )?(\S.*)$")),
    ("on_air", R(r"^what(?:'s| is) on (?!now\b|tv\b|tonight)(.+)$")),
    ("on_air", R(r"^qu'est-ce qui passe sur (.+)$")),
    ("on_air", R(r"^que dan en (.+)$")),
    ("about", R(r"^what(?:'s| is) .*about")),
    ("playing", R(r"^(?:а )?что (?:это |сейчас |тут |там )*(?:играет|идет|за фильм|за сериал|показывают)|как называется (?:этот )?(?:фильм|сериал)|що (?:зараз |це )*(?:грає|іде|за фільм)|what(?:'s| is) (?:playing|this movie|this film|on now)|was lauft|co (?:teraz )?(?:gra|leci)|que esta sonando|qu'est-ce qui passe|cosa sta suonando|o que esta tocando")),
    ("alike", R(r"^(?:а )?(?:есть )?(?:еще )?(?:что-?(?:то|нибудь) |щось )?(?:похож\w+|схож\w+|в том же духе|(?:something |anything )?similar|(?:etwas )?ahnliches|(?:cos )?podobn\w+|(?:algo )?(?:parecid[oa]s?|similar(?:es)?)|(?:quelque chose de )?similaires?|(?:qualcosa di )?simil[ei]|semelhante|benzer\w*)$")),
    ("dislike", R(r"\b(?:не люблю|не нравятся|не нравится|не предлагай|ненавижу|терпеть не могу|не показывай|больше не (?:хочу|надо))|\bне подобаються|\bне пропонуй|(?:i )?(?:don't|do not) (?:like|suggest)|i hate|ich mag kein|nie lubie|no me gusta|je n'aime pas|non mi piac|nao gosto")),
    ("like", R(r"^(?:я |мне |мені )?(?:люблю|нравятся|нравится|обожаю|подобаються)|^i (?:like|love)|^ich mag|^lubie|^me gusta|^j'aime|^mi piac|^gosto")),
    ("who_made", R(r"кто (?:снял|снимал|режиссер|поставил)|чей (?:это )?фильм|режиссер (?:у |фильма)|хто (?:зняв|режисер)|who (?:directed|made)|wer hat .*gedreht|regisseur|kto wyrezyserowal|quien (?:la |lo )?dirigio|qui (?:a |l'a )realise|chi (?:ha |l'ha )diretto|quem dirigiu")),
    ("cast", R(r"кто (?:там |в нем |еще )?(?:играет|снимался|снимается|в ролях|в главн)|какие (?:там )?актер|в ролях|актеры|хто (?:грає|знімав)|які актор|who (?:stars|plays|is in)|\bcast\b|wer spielt|kto (?:tam )?gra|quien actua|qui joue|chi recita|quem (?:atua|joga)")),
    ("rating", R(r"как(?:ая|ой) (?:у него |у нее |у )?.*(?:оценк|рейтинг)|рейтинг|хорош\w+ ли|яка оцінка|what(?:'s| is) the rating|how good|bewertung|jaka ocena|que nota|quelle note|che voto|qual (?:a )?nota")),
    ("length", R(r"сколько (?:он |фильм |она )?(?:идет|длится)|какая длительность|скільки (?:він )?(?:іде|триває)|how long is|wie lang ist|ile trwa|cuanto dura|combien de temps dure|quanto dura")),
    ("about", R(r"о ч[её]м (?!ты)|про что|про що|расскажи (?:мне )?(?:о|об|про|подробнее|побольше)|какой сюжет|розкажи про|what(?:'s| is) .*about|tell me (?:about|more)|worum geht|erzahl|o czym|opowiedz|de que (?:trata|va)|de quoi parle|di cosa parla|sobre o que")),
    ("next_channel", R(r"(?:следующ\w+|наступн\w+|next|nachster|nastepny|siguiente|suivante|prossimo|proximo) (?:канал|channel|kanal|canal\w*|chaine)|(?:канал|channel) (?:дальше|вперед|up)")),
    ("prev_channel", R(r"(?:предыдущ\w+|прошл\w+|попередн\w+|previous|vorheriger|poprzedni|anterior|precedent\w*) (?:канал|channel|kanal|canal\w*|chaine)|(?:канал|channel) (?:назад|back|down)")),
    ("next", R(r"^(?:включи |переключи (?:на )?|поставь )?(?:следующ\w+|дальше|наступн\w+|next|skip|nachste\w*|weiter|nastepn\w+|dalej|siguiente|suivant\w*|prossim\w+|avanti|proxim\w+)(?: (?:песн\w+|трек|сери\w+|станци\w+|пісн\w+|song|track|episode|folge|lied|odcinek|utwor|cancion|episodio|chanson|episode|canzone|musica))?$")),
    ("prev", R(r"^(?:включи |переключи (?:на )?|верни )?(?:предыдущ\w+|прошл\w+|попередн\w+|previous|vorherige\w*|poprzedni\w*|anterior|precedent\w*)(?: (?:песн\w+|трек|сери\w+|пісн\w+|song|track|episode|folge|lied|cancion|chanson|canzone|musica))?$")),
    ("pause", R(r"^(?:поставь (?:на )?|нажми )?(?:пауз\w*|стоп|останови\w*|приостанови\w*|зупини\w*|pause|stop|halt|stopp|anhalten|pauza|zatrzymaj|pausa|para|arrete|ferma|pausar)(?: (?:фильм|музыку|воспроизведение|видео|это|it|the music|the movie|музику|фільм))?$")),
    ("go_on", R(r"(?:продолжи\w*|досмотр\w*|давай досмотр\w*|продовж\w*|додив\w*|continue|resume|keep) (?:смотреть|просмотр|фильм|сериал|что я (?:не )?|дивитися|перегляд|фільм|серіал|watching|my (?:show|movie))|^досмотр\w+|что я не досмотрел|weiterschauen|ogladaj dalej|sigue viendo|reprends (?:le|la|mon)|continua a guardare|continuar (?:a )?assisti")),
    ("resume", R(r"^(?:продолжи\w*|играй|сними с паузы|продолжай|дальше играй|включай обратно|продовж\w*|грай|resume|continue|unpause|play|fortsetzen|abspielen|kontynuuj|graj|continua|sigue|reprends|riprendi)$")),
    ("close", R(r"^(?:закрой|выключи|вимкни|закрий|close|turn off|schliess|zamknij|cierra|ferme|chiudi|fecha)(?: (?:фильм|плеер|музыку|радио|телевизор|канал|видео|все|это|фільм|музику|радіо|it|the (?:movie|music|radio|player)))?$")),
    ("back", R(r"^(?:назад|вернись|вернись назад|back|go back|zuruck|wroc|atras|retour|indietro|voltar)$")),
    ("settings", R(r"(?:открой|покажи|зайди в|відкрий|open|show|offne|otworz|abre|ouvre|apri)?\s*(?:настройки|налаштування|settings|einstellungen|ustawienia|ajustes|parametres|impostazioni|configuracoes)$")),
    ("guide", R(r"(?:открой|покажи|відкрий|open|show) (?:справк|довідк|help)")),
]
PLACES = {"books": r"^(?:мои )?аудиокниг\w*$|^(?:мої )?аудіокниг\w*$|^(?:my )?audiobooks?$", "podcasts": r"^(?:мои )?подкаст\w*$|^(?:my )?podcast\w*$|^podkast\w*$", "home": r"главн\w+|головн\w+|home|start\w*|strona glowna|inicio|accueil", "music": r"раздел музык\w*|^музык\w+$|music$", "tv": r"\bтв$|телевизор|телевидени\w+|телебаченн\w+|\btv\b|fernseh\w+", "radio": r"^радио$|раздел радио",
          "video": r"мои видео|раздел видео|^видео$", "net": r"\bсеть$|серверы|мережа", "lampa": r"\bлампу?\b|\blampa\b"}
PODS = R(r"\b(?:подкаст\w*|podcast\w*|podkast\w*|pódcast\w*)\b")
PODNEW = R(r"нов\w+|свеж\w+|\bnew\b|latest|\bneue\w*|\bnow\w+|nuev\w+|nouveau\w*|nuov\w+|\bnov[oa]s?\b|\byeni\b")
PODFIND = R(r"^(?:найди|поищи|ищи|посоветуй|порекомендуй|предложи|какой|какие|знайди|порадь|find|search|suggest|recommend|suche?|finde|empfiehl|znajdz|polec|busca|recomienda|cherche|conseille|cerca|consiglia|procur[ae]|recomend[ae]|oner)\b")
PODSKIP = R(r"\b(?:найди|поищи|ищи|посоветуй|порекомендуй|предложи|какой-?нибудь|какие|какой|мне|включи|включай|поставь|запусти|продолжи|открой|покажи|послушать|интересн\w+|хорош\w+|про|о|об|по|в|на тему|выпуск\w*|последн\w+|знайди|порадь|увімкни|постав|продовж|find|search|for|suggest|recommend|some|play|continue|resume|open|show|about|the|a|an|episode|of|last|on"
            r"|suche?|finde|empfiehl|spiele?|einen?|uber|folge|den|der|znajdz|polec|wlacz|pusc|odcinek|o|busca|recomienda|pon|un|el|sobre|episodio|del?|cherche|conseille|mets|lance|le|sur|cerca|consiglia|metti|il|su|procur[ae]|recomend[ae]|toca|coloca|um|bul|oner|ac|dinle)\b")


BOOK = R(r"\b(?:аудио-?\s?книг\w*|аудіо-?\s?книг\w*|audio ?books?|horbuch\w*|horbucher\w*|audiobook\w*|audiolibr\w+|livres? audio|audiolivr\w+|sesli kitap\w*|sesli kitab\w*)\b"
         r"|^(?:включи|включай|продолжи|продолжай|поставь|запусти|открой|читай|почитай|увімкни|продовж\w*|читай|постав) (?:мне |мені |мою |дальше |далі )?книг[уи]\b"
         r"|^(?:continue|resume) (?:my |the )?book$|^(?:kitab[ai]) devam")
BOOKLEFT = R(r"сколько .*(?:остал|до конца|слушать)|скільки .*(?:лишил|до кінця)|how (?:much|long)|wie (?:viel|lange)|ile .*zosta|cuanto|combien|quanto|ne kadar")
BOOKSKIP = R(r"^(?:включи|включай|продолжи|продолжай|поставь|запусти|открой|покажи|читай|почитай|найди|увімкни|продовж\w*|постав|знайди|мне|мені|мою|мои|дальше|далі|play|continue|resume|open|show|find|my|the|spiele?|setze|mein|das|fort|weiter|wlacz|pusc|kontynuuj|pon|continua|sigue|el|mi|mets|"
             r"continue|reprends|le|mon|metti|riprendi|il|mio|toca|coloca|o|meu|ac|cal|devam|et)\s+")


def about_book(low):
    """Аудиокниги: продолжить, включить по названию, сколько осталось."""
    if BOOKLEFT.search(low):
        return Act("book_left")
    rest = low
    for word in re.finditer(r"(?:аудио|аудіо)?-?\s?книг\w*|audio ?books?|horbuch\w*|audiobook\w*|audiolibr\w+|livres? audio|audiolivr\w+|sesli kitap\w*|sesli kitab\w*|\bbook\b|kitab[ai]", low):
        rest = low[:word.start()] + " " + low[word.end():]
        break
    rest = " ".join(rest.split()) + " "
    for _i in range(4):
        rest = BOOKSKIP.sub("", rest)
    if not rest.strip() and (OPEN.search(low) or not re.search(r"\s", low)):
        return Act("open", "books")
    return Act("play", rest.strip(), kind="book")


def about_podcast(low):
    """Всё, где прозвучало «подкаст»."""
    if re.search(r"закладк|bookmark|lesezeichen|zakladk|marcador|marque-page|segnalibro|yer imi", low):
        return Act("bookmark")
    text = " ".join(PODS.sub(" ", low).split())
    if PODNEW.search(text) and len(text.split()) < 6 and not PLAY.search(low):
        return Act("pod_new")
    rest = PODNEW.sub(" ", text)
    for _i in range(3):  # служебные слова снимаем только с краёв: внутри названия они свои
        rest = re.sub(rf"^\s*{PODSKIP.pattern}\s*|\s*\b(?:пожалуйста|дальше|выпуск|ac|oner|bul|dinle)\s*$", " ", rest).strip()
    if PODFIND.search(low):
        return Act("pod_find", rest)
    if OPEN.search(low) and not rest:
        return Act("open", "podcasts")
    return Act("play", rest, kind="podcast")


OPEN = R(r"^(?:открой|покажи|перейди (?:в|на|к)|зайди (?:в|на)|відкрий|перейди|open|go to|show|offne|gehe zu|otworz|abre|ouvre|apri|vai a|abra)\s+(?:раздел |мне |the )?(.+)$")
PLAY = R(r"^(?:включи|включай|поставь|запусти|заведи|проиграй|воспроизведи|увімкни|постав|запусти|play|put on|start|turn on|spiele?|mach|wlacz|pusc|graj|pon|reproduce|mets|lance|joue|metti|riproduci|toca|coloca|poe)\s+(?:мне |нам |пожалуйста |мені |me |mir |mi |moi )?(.+)$")
KIND = {"radio": r"(?:радиостанци\w+|станци\w+|радио|радіо\w*|radio|station|stacj\w+|emisora|estacao|stazione)", "tv": r"(?:sender|телеканал\w*|канал\w*|channel|kana\w*|canal\w*|chaine)", "music": r"(?:песн\w+|пісн\w+|музык\w+|музик\w+|альбом\w*|группу|гурт|исполнител\w+|song|music|album|artist|band|lied|musik|piosenk\w+|muzyk\w+|cancion|musica|chanson|musique|canzone)",
        "film": r"(?:фильм\w*|фільм\w*|сериал\w*|серіал\w*|мультфильм\w*|мультик\w*|мультфільм\w*|кино|кіно|movie|film\w*|series|show|serie|serial\w*|pelicula)"}
FIND = R(r"^(?:найди|поищи|ищи|найти|знайди|пошукай|find|search(?: for)?|look for|suche?|finde|znajdz|busca|encuentra|cherche|trouve|cerca|trova|procura|procurar)\s+(.+)$")
MORE = R(r"^(?:а )?(?:еще|другое|другой|другую|не то|не это|нет|неа|что-?нибудь другое|еще варианты|давай другое|не подходит|інше|інший|ще|ні|something else|another(?: one)?|no|next|other|etwas anderes|nein|inny|cos innego|nie|otr[ao](?: cosa)?|autre(?: chose)?|non|altr[ao]|outr[ao](?: coisa)?|nao)$")
YES = R(r"^(?:да|давай|ага|угу|хорошо|ладно|включай|включи|запускай|смотрим|подходит|этот|его|это|так|добре|вмикай|дивимось|yes|yeah|ok|okay|sure|play it|this one|ja|gut|tak|dobrze|si|vale|oui|d'accord|va bene|sim)(?: (?:его|это|этот|давай|включай|включи|it))?$")
SEEN = R(r"(?:уже )?(?:видел\w*|смотрел\w*|бачи\w+|дивив\w+)(?: (?:его|это|уже|вже))?$|(?:i(?:'ve| have) )?(?:already )?seen (?:it|this)|schon gesehen|juz widzial\w*|ya la vi|deja vu|gia visto|ja vi")
LIKE = R(r"(?:похож\w+ на|вроде|наподобие|в духе|как|схож\w+ на|типу|на кшталт|similar to|something like|like|ahnlich wie|so wie|podobn\w+ do|parecid\w+ a|comme|simile a|come|parecido com)\s+(.{2,})$")
TIRED = {"shorter": r"покороче|короче|коротше|shorter|kurzer|krocej|mas cort|plus court|piu breve|mais curt", "newer": r"поновее|новее|посвежее|новіше|newer|neuer|nowsz|mas nuev|plus recent|piu recente|mais nov", "older": r"постарше|старее|старіше|older|alter\b|starsz|mas viej|plus ancien|piu vecchi|mais antig",
         "funny": r"посмешнее|повеселее|полегче|веселіше|funnier|lustiger|smieszniejsz|mas divertid|plus drole|piu divertent|mais engrac", "scary": r"пострашнее|страшніше|scarier", "mine": r"из моего|у меня|только свое|на моем сервере|my own|from my"}


TURKISH = [(re.compile(a), b) for a, b in (  # порядок слов другой: переписываем по-английски, дальше общие правила
    (r"^(.+?) film(?:i|ini) kim yonetti$", r"who directed \1"), (r"^(?:bunu |onu )?kim yonetti$", "who directed it"), (r"^yarim saat sonra kapat$", "turn off in half an hour"), (r"^(.+) (saat|dakika) sonra kapat$", r"turn off in \1 \2"),
    (r"^(.+?) film(?:i|ini) (?:ac|oynat|baslat)$", r"play movie \1"), (r"^(.+?) radyosu(?:nu)? (?:ac|cal)$", r"play radio \1"), (r"^(.+?) kanal(?:i|ini) ac$", r"play channel \1"), (r"^(.+?) sarki(?:si|sini) (?:ac|cal)$", r"play song \1"),
    (r"^muzik (?:ac|cal)$", "play music"), (r"^radyo(?:yu)? ac$", "play radio"), (r"^(?:filme |diziye )?devam et$", "continue watching"), (r"^(?:filmin |bu filmin )?konusu ne$", "tell me about it"), (r"^(.+?)(?: filminin)? konusu ne$", r"tell me about \1"),
    (r"^kim(?:ler)? oynuyor$", "who stars"), (r"^(.+?)(?: filminde|'?d[ea]) kim(?:ler)? oynuyor$", r"who stars in \1"), (r"^(.+?)'?[dt][ea] ne var$", r"what is on \1"), (r"^(.+?) ne zaman$", r"when is \1"), (r"^bu hangi sarki$", "what is this song"),
    (r"^(?:su an(?:da)? )?ne (?:caliyor|oynuyor)$", "what is playing"), (r"^sesi (?:ac|yukselt|artir)$|^daha yuksek$", "louder"), (r"^sesi (?:kis|azalt)$|^daha sessiz$", "quieter"), (r"^sesi kapat$", "mute"), (r"^(.+) (dakika|saniye|saat) (?:ileri|ileriye)(?: sar| git)?$", r"skip \1 \2"),
    (r"^(.+) (dakika|saniye|saat) geri(?:ye)?(?: sar| git)?$", r"back \1 \2"), (r"^baska ses$|^dublaji degistir$", "other audio"), (r"^altyaziyi kapat$", "turn off subtitles"), (r"^altyazi(?:yi)?(?: ac)?$", "subtitles"), (r"^kaydet$|^kayit baslat$", "record"), (r"^kaydi durdur$", "stop recording"),
    (r"^durdur$|^duraklat$", "pause"), (r"^sonraki(?: sarki| bolum)?$", "next"), (r"^onceki(?: sarki| bolum)?$", "previous"), (r"^sonraki kanal$", "next channel"), (r"^onceki kanal$", "previous channel"), (r"^tam ekran$", "full screen"), (r"^kapat$", "close"),
    (r"^baska(?: bir sey)?$|^baskasi$", "something else"), (r"^evet$|^tamam$", "yes"), (r"^daha kisa$", "shorter"), (r"^daha yeni$", "newer"), (r"^birinci(?:si)?$", "one"), (r"^ikinci(?:si)?$", "two"), (r"^ucuncu(?:su)?$", "three"), (r"^dorduncu(?:su)?$", "four"),
    (r"^(.+?)(?:'?[ae])? benzer(?:i|leri)?(?: bir)?(?: film| dizi)?(?: oner)?$", r"suggest something similar to \1"), (r"^benzer(?:i|leri)$", "similar"), (r"^saat kac$", "what time is it"), (r"^merhaba$|^selam$", "hello"), (r"^tesekkurler$|^sag ol$", "thanks"), (r"^(.+) (?:bul|ara)$", r"find \1"),
    (r"^(.+?) ac$", r"play \1"))]
TURKISH_WORDS = {"dakika": "minutes", "saniye": "seconds", "saat": "hour", "bir": "one", "iki": "two", "uc": "3", "dort": "4", "bes": "five", "on": "10", "yirmi": "20", "otuz": "30", "komedi": "comedy", "korku": "horror", "caz": "jazz"}


def from_turkish(raw):
    low = tidy(raw).replace("ı", "i").replace("\u0307", "").replace("’", "'")
    for rx, goal in TURKISH:
        found = rx.match(low)
        if found:
            out = found.expand(goal)
            return " ".join(TURKISH_WORDS.get(w, w) for w in out.split()) if re.match(r"(?:skip|back|turn off|play radio)", out) else out
    low = re.sub(r"(\w+) (?:olmadan|olmayan|disinda)\b", lambda m: "without " + TURKISH_WORDS.get(m[1], m[1]), low)
    low = re.sub(r"(\d0)'?l[ae]r(?:d[ae]n|in)?\b", r"\1s", low)
    return re.sub(r"ne izle\w*|film oner\w*|oner(?:ir misin)?$", "suggest", low)


def understand(raw, last=""):
    """raw - фраза как расслышали; last - о чём шла речь: advice, film, list или пусто. Возвращает Act или None."""
    if base.language == "tr":
        raw = from_turkish(raw)
    low = tidy(raw)
    if not low:
        return None
    n = number(low)
    if last in ("advice", "list"):
        if MORE.search(low):
            return Act("more")
        if SEEN.search(low):
            return Act("seen")
        for name, words in TIRED.items():
            if re.search(words, low):
                return Act("refine", name)
        order = re.sub(r"^(?:включи|открой|давай|покажи|лучше|хочу|запусти|увімкни|play|open|take|spiele?|wlacz|pon|mets|metti)\s+", "", low)
        order = re.sub(r"^(?:the|el|la|le|il|o|der|die|das|den|ten) ", "", order)
        order = re.sub(r"\s*\b(?:вариант|номер|фильм|из них|one|number|nummer|numer|numero|варіант|пункт)\b\s*", " ", order).strip()
        if LAST.search(order) and len(order.split()) == 1:
            return Act("pick", n=-1)
        if len(order.split()) == 1 and (order in NUMBERS or order.isdigit()):
            return Act("pick", n=NUMBERS.get(order, int(order) if order.isdigit() else 0), kind="play" if low != order or True else "")
    if last and YES.search(low):
        return Act("yes")
    if BOOK.search(low) or BOOKLEFT.search(low) and re.search(r"\bкниг[уаиі]\b|\bbook\b|\bbuch|ksiazk|\blibro\b|\blivre\b|\blivro\b|kitab", low):
        return about_book(low)
    if PODS.search(low):
        return about_podcast(low)
    if re.search(r"(?:поставь|сделай|добавь|запомни|создай) (?:закладк|это место)|запомни это место|постав закладк|(?:add|set|make|drop) (?:a )?bookmark|bookmark this", low):
        return Act("bookmark")
    if re.search(r"^(?:что|какая) (?:это )?(?:сейчас )?(?:за )?глава|следующ\w+ глав|наступн\w+ розділ|next chapter|nachstes kapitel|nastepny rozdzial|siguiente capitulo|chapitre suivant|capitolo successivo|proximo capitulo", low):
        return Act("chapter")
    if re.search(r"(?:останов\w*|выключ\w*|зупин\w*|вимкн\w*|stop|turn off) .*(?:после|в конце|після|after|at the end of) .*(?:выпуск|серии|серию|фильма|этого|песни|випуск|episode|this|movie|song)", low):
        return Act("halt")
    early = advise.LIVE.search(low) and re.search(r"вечер|вечір|tonight|heute abend|wiecz|noche|soir|stasera|noite", low)
    for name, rx in RULES:
        if early:
            break
        found = rx.search(low)
        if not found:
            continue
        tail = (found.group(1) if rx.groups and found.group(1) else "") or ""
        if name in ("volume", "speed"):
            if n is None and name == "volume":
                if re.search(r"(?:больш|прибав|выше|up|mas|plus|piu|mais|lauter)", low):
                    return Act("louder")
                if re.search(r"(?:меньш|убав|ниже|down|menos|moins|meno|leiser)", low):
                    return Act("quieter")
            return Act(name, n=n)
        if name in ("seek", "seek_back", "sleep"):
            return Act(name, n=seconds(low))
        if name in ("like", "dislike"):
            keys = genres(low)
            if keys:
                return Act(name, keys=keys)
            if name == "dislike" and last:
                return Act("more")
            continue
        if name in ("who_made", "cast", "rating", "length", "about"):
            return Act(name, title_after(raw, low, name))
        if name == "record":
            rest = re.sub(r"^(?:запиши|записывай|начни запись|record|nimm auf|nagraj|graba|enregistre|registra|grava)\s*(?:это|канал|передачу|мне|this|it)?\s*", "", low)
            return Act(name, rest)
        if name in ("remind_when", "on_air"):
            tail = re.sub(r"\b(?:сегодня|завтра|вечером|сейчас|today|tonight|now|heute|jetzt|dzis|hoy|ahora|aujourd'hui|oggi|hoje|зараз|сьогодні|ввечері)\b", "", tail).strip()
            tail = re.sub(r"^(?:el|la|le|il|the|der|die|das|o|a|l') ?(?=\S{3})", "", tail) if base.language not in ("ru", "uk") else tail
            if not tail:
                continue
            return Act(name, tail, kind="evening" if re.search(r"вечер|ввечері|tonight|heute abend|wieczor|noche|soir|stasera|noite", low) else "")
        return Act(name)
    # что посмотреть
    wish = advise.parse(raw)
    if re.match(r"(?:что|що|what|was|co|que|cosa|покажи)\b", low) and wish.live and re.search(r"вечер|вечір|сегодня|сьогодні|tonight|today|heute|wiecz|dzis|noche|hoy|soir|stasera|oggi|noite|hoje", low):
        wish.asked = True
        return Act("advise", raw, wish=wish)
    if re.search(r"^(?:покажи |включи |открой |какие (?:есть |вышли )?|что )?(?:мне )?(?:новинк|новое кино|нового вышло|новинок)|^(?:show )?(?:me )?(?:the )?(?:new releases|latest movies)", low):
        wish.asked = wish.fresh = True
        return Act("advise", raw, wish=wish)
    if last == "advice" and not wish.asked and (wish.keys or wish.kind or wish.kids or wish.here or wish.minutes or wish.since or wish.land) and len(low.split()) <= 5:
        return Act("narrow", wish=wish)
    if wish.asked and not wish.music:
        return Act("advise", raw, wish=wish)
    found = OPEN.search(low)
    if found:
        for place, words in PLACES.items():
            if re.search(words, found[1]):
                return Act("open", place)
    found = PLAY.search(low)
    if found:
        what = found[1].strip()
        if re.search(r"\s(?:тв|tv|канал|channel|kanal|canal)$", what):
            return Act("play", re.sub(r"\s(?:канал|channel|kanal|canal)$", "", what), kind="tv")
        if re.search(r"\s(?:радио|радіо|radio|fm|фм)$", what) and not re.match(r"(?:что|some|какое)", what):
            return Act("play", what, kind="radio")
        for kind, words in KIND.items():
            m = re.match(rf"^(?:el |la |los |las |le |les |il |lo |gli |o |os |as |die |den |das |какую-?нибудь |любую |любой |любое |какой-?нибудь |some |any |the |a |another |другую |мою |мое |моё |свою )?{words}\b\s*(.*)$", what)
            if m:
                if kind == "film" and (not m[1] or re.match(r"^(?:для|какой|какую|про|о|на вечер|с|без|for|about|fur|dla|para|pour|per)\b", m[1])):
                    wish.asked = True
                    return Act("advise", raw, wish=wish)
                rest = re.sub(r"^(?:под названием|группы|певца|певицы|by|called|von|de|di)\s+", "", m[1]).strip()
                return Act("play", rest, n=number(rest) if kind == "tv" else None, kind=kind)
        if re.match(r"^(?:что-?нибудь|чего-?нибудь|что-?то|щось|something|anything|etwas|cos|algo|quelque chose|qualcosa)\b", what):
            return Act("advise", raw, wish=wish) if not SONGS.search(what) else Act("play", "", kind="music")
        return Act("play", what)
    if wish.asked and wish.music:
        return Act("play", "", kind="music")
    found = FIND.search(low)
    if found:
        what = found[1]
        for kind, words in KIND.items():
            m = re.match(rf"^{words}\s+(.+)$", what)
            if m:
                return Act("find", m[1], kind=kind)
        return Act("find", what)
    return None


SONGS = R(r"послуша|музык|песн|музик|пісн|listen|music|song|musik|horen|muzyk|musica|musique")


def genres(low):
    return [k for k, r in taste.FOUND.items() if r.search(low)]


def title_after(raw, low, name):
    """«Кто снял фильм Дюна?» -> «Дюна»; «о чём он?» -> пусто: речь о том, что на экране."""
    text = re.sub(r"[«»„“”\"().!?;…]+", " ", raw)
    text = re.sub(r"^\s*(?:а|и|ну|скажи|подскажи|so|and|und|a)\s+", "", re.sub(r"\s+", " ", text).strip(), flags=re.I)
    head = {"who_made": r"^.*?(?:снял|снимал|режисс[её]р\w*|поставил|зняв|режисер\w*|directed|made|gedreht|dirigi[oó]|r[eé]alis[eé]|diretto|dirigiu|wyre[zż]yserowa[lł])", "cast": r"^.*?(?:играет|играют|снимался|снимается|ролях|акт[её]р\w*|грає|знімався|stars in|plays in|is in|cast of|spielt|gra|act[uú]a|joue|recita|atua)",
            "rating": r"^.*?(?:оценк\w*|рейтинг\w*|оцінк\w*|rating|good|bewertung|ocena|nota|note|voto)", "length": r"^.*?(?:ид[её]т|длится|длительность|триває|іде|long is|lang ist|trwa|dura|dure)",
            "about": r"^.*?(?:о ч[её]м|про что|про що|сюжет|расскажи(?: мне)? (?:о|об|про)|розкажи про|подробнее|побольше|what(?:'s| is)|tell me about|more|worum geht es in|o czym jest|trata|parle|parla|sobre o que [eé])"}[name]
    rest = re.sub(head, "", text, count=1, flags=re.I).strip(" ,-:")
    rest = re.sub(r"^(?:у |в |во |для |of |for |in |bei |de |di |w )?(?:этого |этом |this |the |des )?(?:фильм\w*|фільм\w*|сериал\w*|серіал\w*|кино|movie|film\w*|show|series|serie|serial\w*|pel[ií]cula)\b\s*", "", rest, flags=re.I)
    rest = re.sub(r"^(?:у|в|во|of|in|for|о|об|про|about|w)\s+", "", rest, flags=re.I)
    rest = re.sub(r"\s*\b(?:about|gedreht|на самом деле|вообще|там)\s*$", "", rest, flags=re.I).strip()
    if fold(rest) in ("", "он", "она", "оно", "это", "этот", "нем", "него", "нее", "ней", "там", "it", "this", "that", "that one", "is it", "er", "es", "him", "він", "це", "нього", "фильме", "фильма", "и", "or", "или"):
        return ""
    return rest


# ---- похожие названия ----------------------------------------------------------------------------
LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ", "a b v g d e e j z i i k l m n o p r s t u f h c c s s  i  e u a i i e g".split(" ")))


CARDINAL = {w: n for w, n in NUMBERS.items() if w in "один два три четыре пять шесть семь восемь девять десять two three four five zwei drei vier dwa trzy dos tres deux trois due tre dois чотири одна одно".split()}


@lru_cache(60000)
def sound(text):
    """Как звучит, без оглядки на письмо: «Дискавери» и «Discovery», «Рамштайн» и Rammstein становятся почти одинаковыми."""
    low = fold(text)
    low = " ".join(str(CARDINAL.get(w, w)) for w in low.split())
    low = re.sub(r"\b(?:hd|fhd|uhd|4k|sd|orig|тв|tv|fm|фм|канал|радио|radio)\b", " ", low)
    out = "".join(LATIN.get(c, c) for c in low)
    for a, b in (("dj", "j"), ("ge", "je"), ("gi", "ji"), ("sch", "s"), ("tch", "c"), ("ch", "c"), ("sh", "s"), ("zh", "j"), ("ph", "f"), ("th", "t"), ("ck", "k"), ("qu", "kv"), ("x", "ks"), ("w", "v"), ("y", "i"), ("q", "k"), ("ee", "i"), ("oo", "u"), ("ou", "u"), ("ei", "ai"), ("c", "k")):
        out = out.replace(a, b)
    out = re.sub(r"[^a-z0-9]+", "", out)
    return re.sub(r"(.)\1+", r"\1", out)


def likeness(text, name):
    """Насколько похожи два названия, от 0 до 1."""
    a, b = sound(text), sound(name)
    if not a or not b:
        return 0
    if a == b:
        return 1.0
    if len(a) > 3 and (b.startswith(a) or a.startswith(b) and len(b) > 3 and len(b) > len(a) * .6):
        return .93
    if 2 * min(len(a), len(b)) / (len(a) + len(b)) < .7:
        return 0
    m = difflib.SequenceMatcher(None, b, a)
    k = m.ratio() if m.quick_ratio() >= .7 else 0
    return k if len(a) > 6 or k >= .8 else 0


def closest(text, names, least=.7):
    """Номер самого похожего названия или None. names - список строк."""
    best = max(((likeness(text, n), -i) for i, n in enumerate(names)), default=(0, 0))
    return -best[1] if best[0] >= least else None


CASES = (("ом", ""), ("ем", "й"), ("ем", ""), ("ой", "а"), ("ей", "я"), ("ым", ""), ("им", "ий"), ("ским", "ский"), ("а", ""), ("я", "й"), ("ого", "ий"), ("ой", "ая"), ("ою", "а"))


def nominative(name):
    """«Джимом Керри» -> [«Джимом Керри», «Джим Керри», …]: каталог знает только именительный падеж."""
    out = [name]
    parts = name.split()
    forms = []
    for w in parts:
        forms.append([w] + [w[: -len(a)] + b for a, b in CASES if fold(w).endswith(a) and len(w) - len(a) >= 2])
    first = [f[1] if len(f) > 1 else f[0] for f in forms]
    out.append(" ".join(first))
    if len(parts) > 1:
        for a in forms[0][:3]:
            for b in forms[-1][:4]:
                out.append(" ".join([a, *parts[1:-1], b]))
    return list(dict.fromkeys(out))[:9]
