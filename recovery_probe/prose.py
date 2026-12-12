"""Lossless English description of an evidence observation. No access to case IDs."""


def describe(view):
    fields = ", ".join(f"{k} is {v}" for k, v in view["fields"].items())
    refs = view["refs"]
    linked = "unknown (service unavailable)" if refs is None else (", ".join(refs) or "none")
    return (f"The {view['domain']} request {view['request']} has response {view['response']}. "
            f"The intent is {view['intent']}. The requested {fields}. "
            f"The number of matches is {view['matching_count']}. "
            f"The matching committed request IDs are {linked}. "
            f"The attempt is {view['attempt']}.")
