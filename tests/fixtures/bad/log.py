import orjson
def dump(x):
    return orjson.dumps({"v": x})
