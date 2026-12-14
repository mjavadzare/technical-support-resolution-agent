import unicodedata


def search_text(value):
    """Search projection only. Original customer text and report identity stay intact."""
    return unicodedata.normalize("NFKC", value).casefold().translate(str.maketrans("يك", "یک"))
