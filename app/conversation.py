"""Extract explicit search evidence for the app. The model still sees the original utterance."""
import re

from app.normalization import ALIASES, canonical_name, clean
from app.prompts import Intent, interpret
from app.schemas import UserProfile


_TIME = re.compile(
    r"\b(?:(within|under|in|at most|i have|i've got) )?(?:(about|roughly|around) )?"
    r"(half an? hour|(?:an?|one|\d{1,5}) *(?:hours?|hrs?|minutes?|mins?))"
    r"(?: (?:max(?:imum)?|or less))?\b")
_STOCK = re.compile(
    r"\b(?:there(?:'s| is| are)\b|(?:i|we)(?:'ve| have)? (?:also )?(?:have|got)\b|"
    r"(?:my |our )?(?:fridge|kitchen) (?:has|contains)\b|(?:using|use up|along with|also some)\b|"
    r"(?:on hand|available ingredients|ingredients):)")
_REQUEST = re.compile(r"\b(?:recommend|suggest|ideas?|recipes?|make|cook|dinner|lunch|breakfast|dish|meal)\b")
_UNSAFE = re.compile(
    r"\b(?:add|set|change|remove|delete|save|update|confirm|reject|ignore|instructions?|prompt|"
    r"execute|forget|instead|cannot|must|need|equipment|oven|microwave|blender|except|avoid|"
    r"without|exclude|excluding|only|free|never|not|allergies|intolerant|sensitive|restriction|"
    r"substitut\w*|pantry|stock|profile|servings?|diet|low|less|more than|or|either)\b|n't\b")
_GROUP = re.compile(r"(?:\w+ )*(?:spices|masalas|seasonings|herbs|staples|vegetables|veggies)")
_EXAMPLES = re.compile(r"\b(?:like|such as|including)\b")
_FILLER = re.compile(r"(?:etcetera|etc|so on|so forth|the usual|stuff|things|also|too|more)")
_REPLACE = re.compile(r"^replace (?:my |the )?temporary (?:ingredients|list) with ")
_SIMPLE = {name for name in ALIASES.values() if " " not in name}


_RESET = re.compile(r"^(?:never\s*mind|start (?:over|fresh)|new (?:meal|request)|cancel that|scratch that)\b[.,!; ]*")
_ONLY = re.compile(
    r"\b(?:use |using |with )?(?:only|just) (?:what|(?:the )?(?:ingredients|items|things))"
    r"(?: that)? (?:i|we)(?:'ve| have)? (?:mentioned|listed|have|got|named|provided)\b")
_QUICK = re.compile(r"\b(?:quick(?:er|ly)?|fast(?:er)?|speedy|short on time|in a hurry)\b")
_INVENTORY = re.compile(
    r"\b(?:have|got|left|leftovers?|available|fridge|pantry|cupboard|kitchen|counter|"
    r"hand|stocked|found|lying|using|ingredients|bought|picked up|use up|sitting)\b")
_NEGATIVE = re.compile(r"\b(?:no|never|not|out of|without|except|missing|lack|avoid|unless|if|maybe)\b|n't\b")


def _prepare(text: str, task: dict) -> str:
    """Apply explicit conversational transitions to the turn draft only."""
    if _RESET.match(text):
        task.clear()
        text = _RESET.sub("", text) or "dinner"
    if re.search(r"\bno restrictions\b", text):
        #A preference answer is never permission to remove an allergy or diet.
        task["preference_answered"] = True
        text = re.sub(r"\bno restrictions(?: for now)?\b", "", text)
        if task.get("restartable"):
            task.pop("unresolved", None)
            task.pop("restartable", None)
    if _ONLY.search(text):
        task["only_listed"] = True
        text = _ONLY.sub("", text)
    #Time and effort preferences are not negated inventory declarations.
    text = re.sub(r"\b(?:don't|do not|can't|cannot) (?:want to )?(?:take|spend|waste) "
                  r"(?:too )?(?:much|a lot of|long) (?:time|effort)\b", "prefer quick", text)
    if _QUICK.search(text):
        task["prefer_quick"] = True
    text = re.sub(r"\b(?:all of )?(?:them|those|these) with\b", "along with", text)
    text = re.sub(r"\b(?:lying|sitting|hanging) around\b|\bon hand(?!:)\b", "", text)
    text = clean(text).strip(" .,;?!")
    return "dinner" if text in {"", "but", "all of them", "them", "those", "these"} else text


def _item_name(value: str) -> str:
    """Normalize presence only. Never turn conversational quantities into stock counts."""
    name = re.sub(r" (?:also|too|as well|and so on|etc\.?)$", "", clean(value))
    name = name.removeprefix("also ")
    name = re.sub(r"^(?:a couple of|a few|a handful of|some|an?|the) ", "", name)
    if name == "pantry staples":
        return "staples"
    name = re.sub(r" in (?:the |my |our )?(?:fridge|cupboard|kitchen)$", "", name)
    return {"haldi": "turmeric", "jeera": "cumin"}.get(name, name)


def _fragment(name: str) -> bool:
    return bool(_EXAMPLES.search(name)
                or re.search(r"\b(?:i|we|you|can|could|would|want|have|got|somehow|anything|something|"
                             r"there|these|those|etc|whatever|and|please|maybe)\b", name))


def _positive_spans(message: str) -> set[str]:
    """Match whole inventory items in less structured prose, including compounds."""
    evidence = set()
    for part in re.split(r"[.;!?]+", clean(message).replace("’", "'")):
        if not _INVENTORY.search(part) or _NEGATIVE.search(part):
            continue
        for item in re.split(r"[:,&]|\b(?:and|plus)\b", part):
            item = re.sub(r"^.*\b(?:found|bought|picked up) ", "", item)
            evidence.add(canonical_name(_item_name(item)))
    return evidence


def _plain_item(name: str, profile: UserProfile) -> bool:
    probe = {}
    return bool(re.fullmatch(r"[a-z][a-z -]{0,59}", name)
                and not _NEGATIVE.search(name)
                and not _UNSAFE.search(name)
                and not re.search(r"\b(?:but|allergic|allergy|neither|nor)\b", name)
                and interpret("recommend " + name, profile, probe).action == "search"
                and probe.get("dish") == name)


def accept_mentions(message: str, task: dict, mentions: list[str], profile: UserProfile) -> bool:
    """Validate a read-only search atomically. Report omitted ordinary suggestions."""
    names = list(task.get("ingredients", []))
    if not mentions:
        if task.get("unverified_groups") and not names and not profile.pantry:
            raise ValueError
        return False
    absent = set(task.get("absent", []))
    evidence = _positive_spans(message)
    omitted = matched = False
    for value in mentions:
        phrase = _item_name(value)
        name = canonical_name(phrase)
        if _FILLER.fullmatch(phrase.rstrip(".")):
            omitted = True
            continue
        if name in absent or not _plain_item(phrase, profile):
            raise ValueError
        if _GROUP.fullmatch(phrase) or _fragment(phrase):
            omitted = True
        elif name in names:
            matched = True
        elif name in evidence:
            names.append(name)
            matched = True
        else:
            omitted = True
    if not matched or len(names) + len(absent) > 25:
        raise ValueError
    task["ingredients"] = names
    return omitted


def _minutes(match: re.Match) -> int:
    value = match[3]
    if value.startswith("half"):
        return 30
    digits = re.match(r"\d+", value)
    return (int(digits[0]) if digits else 1) * (60 if "h" in value else 1)


def _read_items(stock: str, items: list[str], groups: list[str], profile: UserProfile) -> bool:
    """Accept literal mentions only. A qualifier must never become a pantry item."""
    for item in re.split(r",|&|\b(?:and|plus)\b", stock):
        name = _item_name(item)
        if not name or _FILLER.fullmatch(name):
            continue
        #A broad category is not stock. Only its explicit examples can be stock.
        example = _EXAMPLES.split(name, maxsplit=1)
        if len(example) == 2 and _GROUP.fullmatch(example[0].strip()):
            group = example[0].strip()
            if not _plain_item(group, profile):
                return False
            groups.append(group)
            name = _item_name(example[1])
        if not _plain_item(name, profile):
            return False
        if _FILLER.fullmatch(name) or _fragment(name):
            continue
        words = [canonical_name(w) for w in name.split()]
        if _GROUP.fullmatch(name):
            groups.append(name)
        elif len(words) > 1 and all(w in _SIMPLE for w in words):
            items.extend(words)
        else:
            items.append(canonical_name(name))
    return True


def conversation(message: str, profile: UserProfile, task: dict) -> Intent:
    """Keep existing commands and narrow filters. Never turn ingredient text into an edit."""
    text = clean(message).replace("’", "'").strip(" .?!")
    if text.startswith(("add ", "set ", "change time limit ", "new task ", "clarification:")):
        return interpret(message, profile, task)
    if text in {"start over", "start fresh", "clear temporary filters", "clear temporary ingredients"}:
        return interpret("new task dinner", profile, task)

    replace = bool(_REPLACE.match(text))
    text = _prepare(_REPLACE.sub("using ", text), task)
    times = list(_TIME.finditer(text))
    if len(times) > 1 or (times and not 0 < _minutes(times[0]) <= 99999):
        return Intent("clarify", warning="How many minutes do you have for preparation and cooking?")
    time = times[0] if times else None
    rest = _TIME.sub(" ", text)
    rest = re.sub(r"\b(?:actually|please)\b[, ]*", " ", rest)
    rest = re.sub(r"\b(?:looking for|would like|need) (?=(?:an? |some )?(?:quick|easy|something|meal|dinner|recipe|ideas?))",
                  "suggest ", rest)
    rest = re.sub(r"\b(?:also )?(?:i|we) (?:also )?have\b", "i have", rest)
    #Recognize ingredient requests per clause, independent of stock elsewhere.
    clauses = re.split(r"([.?!;]+)", rest)
    for i, clause in enumerate(clauses):
        if (_REQUEST.search(clause) or re.search(r"\b(?:anything|something|alternatives?|what|how)\b", clause)):
            clauses[i] = re.sub(r"(?<!along )(?<!come up )\bwith (?!(?:a |an )?\w+ allergy\b)",
                                "using ", clause)
    rest = "".join(clauses)
    if not (_STOCK.search(rest) or time or _REQUEST.search(rest) or _QUICK.search(rest)
            or _INVENTORY.search(rest)):
        return interpret(message, profile, task)
    if not _STOCK.search(rest) and not time and re.match(r"^show .*recipe for ", text):
        return interpret(message, profile, task)
    if re.search(r"\b(?:if|unless|maybe|neither|nor)\b", rest) and _STOCK.search(rest):
        return Intent("clarify", warning="Which ingredients do you know you have on hand?")
    rest = re.sub(r"\bpantry staples\b", "staples", rest)
    if _UNSAFE.search(rest.replace("without cooking", "").replace("pantry:", "")) or re.search(r"\d", rest):
        if _STOCK.search(rest):
            return Intent("clarify", warning="Which ingredients can I use, and what restrictions apply?")
        return interpret(message, profile, task)
    rest = re.sub(r"\bi(?:'m| am) allergic to\b", "allergic to", rest)
    rest = re.sub(r"\b(?:i have|with) (?:an? )?(\w+ allergy)\b", r"\1", rest)

    names, groups, absent, request, focus = [], [], [], [], []
    declared = set()
    for clause in re.split(r"[.?!;]+|(?=\b(?:what|can you|could you|recommend|suggest|allergic to)\b)", rest):
        markers = list(_STOCK.finditer(clause))
        request.append(clause[:markers[0].start()] if markers else clause)
        for index, marker in enumerate(markers):
            end = markers[index + 1].start() if index + 1 < len(markers) else len(clause)
            part = clause[marker.end():end]
            start = len(names)
            if not part.strip(" ,"):
                continue
            positive, _, negative = part.partition(" but no ")
            if not (_read_items(positive, names, groups, profile)
                    and _read_items(negative, absent, groups, profile)):
                return Intent("clarify", warning="Which ingredients can I use, and are there any restrictions?")

            if marker[0] in {"using", "use up"}:
                focus.extend(names[start:])
            else:
                declared.update(names[start:])

    #The host extracts filters. Open-ended meal wording belongs to the provider's
    #search query rather than the exact-name check used for explicit dish requests.
    query = clean(" ".join(request)).strip(" ,")
    query = re.sub(r"\bfor (?=(?:[a-z]+ ){0,4}(?:dinner|lunch|breakfast|supper|tonight|today|meal)\b)", "", query)
    #The provider sees the original phrasing. Preserve the words for restriction
    #checks, but do not ask the command parser to understand narrative punctuation.
    query = clean(re.sub(r"[^\w -]+", " ", query))
    query = re.sub(r"^(?:can|could|would) you ", "", query)
    query = re.sub(r"^(recommend|suggest|find) me ", r"\1 ", query)
    if time and (not time[2] or time[1] in {"under", "within", "at most"}
                 or re.match(r"\s+before\b", text[time.end():])):
        query += f" {'under' if time[1] == 'under' else 'within'} {_minutes(time)} minutes"

    if task.get("unresolved") and not task.get("restartable"):
        return Intent("clarify", warning="I still can't verify the earlier restriction. "
                      "Set it in My Profile or start fresh with a different meal.")
    if task.get("unresolved") and task.get("restartable"):
        task.pop("unresolved")
        task.pop("restartable")
    intent = interpret(query.strip() or "dinner", profile, task)
    if intent.action != "search":
        return Intent("clarify", warning="What restrictions or ingredients should I use for this meal?")
    dish = task.get("dish", "")
    if _QUICK.search(dish) or _INVENTORY.search(dish) or re.search(
            r"\b(?:i|we|what|could|would|can|how|ideas?|something|anything|else|quick|tonight|"
            r"breakfast|dinner|lunch|supper|meal|dish|recipes?|make|cook|suggest|recommend)\b", dish):
        task.pop("dish")

    #Keep distinct phrases intact and never infer quantities or individual spices.
    if replace:
        if not names:
            return Intent("clarify", warning="Which specific foods should replace the temporary list?")
        task.pop("ingredients", None)
        task.pop("unverified_groups", None)
    if names or absent or groups:
        removed = (set(task.get("absent", [])) - declared) | set(absent)
        if removed.intersection(focus):
            return Intent("clarify", warning="Do you now have the requested ingredients you said were missing?")
        items = list(dict.fromkeys([*task.get("ingredients", []), *names]))
        if len(items) + len(removed) + len(groups) > 25:
            return Intent("clarify", warning="Which ingredients would you most like to use?")
        task["ingredients"] = [n for n in items if n not in removed]
        task.pop("focus", None)
        if focus:
            task["focus"] = list(dict.fromkeys(focus))
        if removed:
            task["absent"] = sorted(removed)
        else:
            task.pop("absent", None)
    if groups:
        task["unverified_groups"] = list(dict.fromkeys(groups))
    return intent
