class RuleError(Exception):
    pass


def key_of(name):
    if not isinstance(name, str) or "." not in name or name.startswith(".") or name.endswith("."):
        raise RuleError("неверное имя")
    return name.rsplit(".", 1)[1].lower()


def summary(names):
    if not names:
        return None
    counts = {}
    for name in names:
        key = key_of(name)
        counts[key] = counts.get(key, 0) + 1
    return sorted(counts.items())


def describe(result):
    if not result:
        return "нет"
    return ", ".join(f"{key}: {count}" for key, count in result)
