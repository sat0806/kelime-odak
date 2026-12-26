import re
from array import array


def build_tokens(sections):
    words, thresholds, labels = [], [], []
    for section_name, text in sections:
        chunks = re.findall(r"\S+", text)
        if chunks:
            words.extend(chunks)
            thresholds.append(len(words))
            labels.append(section_name)
    return words, thresholds, labels


def ending(word):
    text = word.rstrip("\"'”’)]}»")
    if text.casefold() in {"dr.", "prof.", "doç.", "sn.", "örn.", "vb.", "vs.", "mr.", "mrs."}:
        return 0
    if text.endswith((".", "!", "?", "…")):
        return 65
    if text.endswith((",", ";", ":")):
        return 25
    return 0


def sentence_start(words, pos):
    while pos > 0 and ending(words[pos-1]) != 65:
        pos -= 1
    return pos


class Timing:
    """Cumulative weights in hundredths of one nominal word."""
    def __init__(self, words):
        self.count = len(words)
        self.punctuation = True
        self.adaptive = False
        self.pauses = array("Q", [0])
        self.lengths = array("Q", [0])
        for word in words:
            self.pauses.append(self.pauses[-1] + ending(word))
            length = sum(c.isalnum() for c in word)
            self.lengths.append(self.lengths[-1] + min(60, max(0, length - 7) * 6))

    def remaining(self, pos, speed):
        weight = 100 * (self.count - pos)
        if self.punctuation:
            weight += self.pauses[-1] - self.pauses[pos]
        if self.adaptive:
            weight += self.lengths[-1] - self.lengths[pos]
        return round(600 * weight / speed)

    def delay(self, pos, speed, size=1):
        return self.remaining(pos, speed) - self.remaining(min(pos + size, self.count), speed)

    def target_speed(self, pos, minutes):
        limit = minutes * 60000
        for speed in range(100, 651):
            if self.remaining(pos, speed) <= limit:
                return speed
        return None


def duration(ms):
    minutes, seconds = divmod((ms + 999) // 1000, 60)
    return f"{minutes} dk {seconds:02d} sn"


def group_stop(words, pos, size, boundary):
    stop = min(pos + size, boundary, len(words))
    for i in range(pos, stop-1):
        if ending(words[i]) == 65:
            return i+1
    return stop
