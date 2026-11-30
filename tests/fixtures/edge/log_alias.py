import orjson as oj
def dump(x):
    return oj.dumps({"v": x})
