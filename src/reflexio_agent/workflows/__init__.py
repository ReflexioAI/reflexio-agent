import json

from reflexio_agent.workflows import programs


def steps(body):
    result = json.loads(body) if isinstance(body, str) else body
    if isinstance(result, list) and 1 <= len(result) <= 20 and isinstance(result[0], dict):
        programs.validate(result)
        return result
    if (
        not isinstance(result, list)
        or not 1 <= len(result) <= 20
        or not all(isinstance(s, str) and s.strip() for s in result)
    ):
        raise ValueError("A workflow is a list of one to twenty step instructions")
    return result
