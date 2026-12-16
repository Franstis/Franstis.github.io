"""Co-authors left out of the Networks page (the co-author map and the author
network), for anyone who objects to being shown there (GDPR, Art. 21).

Add one line per person to HIDDEN as "Surname, I" (surname, a comma, the first
initial), for example "Rossi, M". Accents and capitals don't matter. They are
left out at the next build of the site. Their names stay in the author lists
of the papers themselves, which are the published bibliographic records.
"""
import re
import unicodedata

HIDDEN = [
    # "Surname, I",
]


def _plain(text):
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]+", " ", text.lower()).split()


def _key(name):
    """(surname words, first initial) from "Surname, Given" or "Given Surname"."""
    if "," in name:
        surname, given = name.split(",", 1)
        surname, given = _plain(surname), _plain(given)
    else:
        words = _plain(name)
        surname, given = words[-1:], words[:-1]
    return surname, (given[0][0] if given else "")


_HIDDEN = [_key(n) for n in HIDDEN]


def is_hidden(name):
    """Whether a name, in either form, belongs to someone in HIDDEN. A
    "Given Surname" name matches when it ends with the listed surname, so
    multi-word surnames work too."""
    if not name or not _HIDDEN:
        return False
    if "," in name:
        surname, initial = _key(name)
        return any(surname == s and (not i or initial == i) for s, i in _HIDDEN)
    words = _plain(name)
    for s, i in _HIDDEN:
        if s and words[-len(s):] == s and len(words) > len(s):
            if not i or words[0][0] == i:
                return True
    return False


def drop_from_author_network(raw):
    """SciX's author network without the hidden co-authors (in place, and returned)."""
    if not _HIDDEN:
        return raw
    try:
        for group in raw["data"]["root"]["children"]:
            group["children"] = [c for c in group.get("children", []) if not is_hidden(str(c.get("name", "")))]
    except (KeyError, TypeError):
        pass
    return raw
