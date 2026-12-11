import json


def steps(body):
    result = json.loads(body) if isinstance(body, str) else body
    if (
        not isinstance(result, list)
        or not 1 <= len(result) <= 20
        or not all(isinstance(s, str) and s.strip() for s in result)
    ):
        raise ValueError("A workflow is a list of one to twenty step instructions")
    return result
