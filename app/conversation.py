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
    r"\b(?:(?:i|we)(?:'ve| have)? (?:also )?(?:have|got)\b|"
    r"(?:my |our )?(?:fridge|kitchen) (?:has|contains)\b|(?:using|use up|along with|also some)\b|"
    r"(?:on hand|available ingredients|ingredients):)")
_REQUEST = re.compile(r"\b(?:recommend|suggest|ideas?|recipes?|make|cook|dinner|lunch|breakfast|dish|meal)\b")
_UNSAFE = re.compile(
    r"\b(?:add|set|change|remove|delete|save|update|confirm|reject|ignore|instructions?|prompt|"
    r"execute|forget|instead|cannot|must|need|equipment|oven|microwave|blender|except|avoid|"
    r"without|exclude|excluding|only|free|never|not|allergies|intolerant|sensitive|restriction|"
    r"substitut\w*|pantry|stock|profile|servings?|diet|low|less|more than|or|either)\b|n't\b")
_GROUP = re.compile(r"(?:\w+ )*(?:spices|masalas|seasonings|herbs|staples)")
_SIMPLE = {name for name in ALIASES.values() if " " not in name}


def _minutes(match: re.Match) -> int:
    value = match[3]
    if value.startswith("half"):
        return 30
    digits = re.match(r"\d+", value)
    return (int(digits[0]) if digits else 1) * (60 if "h" in value else 1)


def _read_items(stock: str, items: list[str], groups: list[str], profile: UserProfile) -> bool:
    """Accept literal mentions only. A qualifier must never become a pantry item."""
    for item in re.split(r",|&|\b(?:and|plus)\b", stock):
        name = item.strip().removeprefix("some ").removesuffix(" too")
        if not name:
            continue
        probe = {}
        if (not re.fullmatch(r"[a-z][a-z -]{0,59}", name)
                or re.search(r"\b(?:no|but|allergic|allergy|neither|nor|unless|if|maybe)\b", name)
                or interpret("recommend " + name, profile, probe).action != "search"
                or probe.get("dish") != name):
            return False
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

    times = list(_TIME.finditer(text))
    if len(times) > 1 or (times and not 0 < _minutes(times[0]) <= 99999):
        return Intent("clarify", warning="How many minutes do you have for preparation and cooking?")
    time = times[0] if times else None
    rest = _TIME.sub(" ", text)
    rest = re.sub(r"\b(?:actually|please)\b[, ]*", " ", rest)
    rest = re.sub(r"\b(?:also )?(?:i|we) (?:also )?have\b", "i have", rest)
    if not _STOCK.search(rest) and _REQUEST.search(rest) and "come up with" not in rest:
        rest = re.sub(r"\bwith (?!(?:a |an )?\w+ allergy\b)", "using ", rest)
    if not (_STOCK.search(rest) or time or _REQUEST.search(rest)):
        return interpret(message, profile, task)
    if not _STOCK.search(rest) and not time and re.match(r"^show .*recipe for ", text):
        return interpret(message, profile, task)
    if re.search(r"\b(?:if|unless|maybe|neither|nor)\b", rest) and _STOCK.search(rest):
        return Intent("clarify", warning="Which ingredients do you know you have on hand?")
    if _UNSAFE.search(rest.replace("without cooking", "")) or re.search(r"\d", rest):
        if _STOCK.search(rest):
            return Intent("clarify", warning="Which ingredients can I use, and what restrictions apply?")
        return interpret(message, profile, task)
    rest = re.sub(r"\bi(?:'m| am) allergic to\b", "allergic to", rest)
    rest = re.sub(r"\b(?:i have|with) (?:an? )?(\w+ allergy)\b", r"\1", rest)

    names, groups, absent, request = [], [], [], []
    for clause in re.split(r"[.?!;]+|(?=\b(?:what|can you|could you|recommend|suggest|allergic to)\b)", rest):
        parts = _STOCK.split(clause)
        request.append(parts[0])
        for part in parts[1:]:
            if not part.strip(" ,"):
                continue
            positive, _, negative = part.partition(" but no ")
            if not (_read_items(positive, names, groups, profile)
                    and _read_items(negative, absent, groups, profile)):
                return Intent("clarify", warning="Which ingredients can I use, and are there any restrictions?")

    #The host extracts filters. Open-ended meal wording belongs to the provider's
    #search query rather than the exact-name check used for explicit dish requests.
    query = clean(" ".join(request)).strip(" ,")
    query = re.sub(r"\bfor (?=dinner|lunch|breakfast|supper|tonight|today|a meal)", "", query)
    query = clean(re.sub(r"[,']+", " ", query))
    query = re.sub(r"^(?:can|could|would) you ", "", query)
    query = re.sub(r"^(recommend|suggest|find) me ", r"\1 ", query)
    if time and (not time[2] or time[1] in {"under", "within", "at most"}):
        query += f" {'under' if time[1] == 'under' else 'within'} {_minutes(time)} minutes"

    if task.get("unresolved") and task.get("restartable"):
        task.pop("unresolved")
        task.pop("restartable")
    intent = interpret(query.strip() or "dinner", profile, task)
    if intent.action != "search":
        return Intent("clarify", warning="What restrictions or ingredients should I use for this meal?")
    dish = task.get("dish", "")
    if re.search(r"\b(?:i|we|what|could|would|can|how|ideas?|something|anything|else|quick|tonight|"
                 r"breakfast|dinner|lunch|supper|meal|dish|recipes?|make|cook|suggest|recommend)\b", dish):
        task.pop("dish")

    #Keep distinct phrases intact and never infer quantities or individual spices.
    if names or absent or groups:
        removed = (set(task.get("absent", [])) - set(names)) | set(absent)
        items = list(dict.fromkeys([*task.get("ingredients", []), *names]))
        if len(items) + len(removed) + len(groups) > 25:
            return Intent("clarify", warning="Which ingredients would you most like to use?")
        task["ingredients"] = [n for n in items if n not in removed]
        if removed:
            task["absent"] = sorted(removed)
        else:
            task.pop("absent", None)
    if groups:
        task["unverified_groups"] = list(dict.fromkeys(groups))
    return intent
