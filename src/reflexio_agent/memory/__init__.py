def excerpt(body: str) -> str:
    """Keep discovery proportional to the number of relevant notes."""
    return next((part.strip()[:400] for part in body.split("\n\n") if part.strip()), "")
