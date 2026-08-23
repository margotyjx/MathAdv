"""Shared path helpers for benchmark runners."""


def category_folder_segment(category_args):
    """
    When ``--category`` filters are used, return a subdirectory name under the model's results folder.

    Returns ``None`` when no category filter is in effect (full benchmark: keep legacy flat layout).
    Multiple categories (one run) use a sorted ``__``-joined name.
    """
    if not category_args:
        return None
    wanted = set()
    for item in category_args:
        for part in str(item).split(","):
            p = part.strip()
            if p:
                wanted.add(p)
    if not wanted:
        return None
    if len(wanted) == 1:
        return next(iter(wanted))
    return "__".join(sorted(wanted))
