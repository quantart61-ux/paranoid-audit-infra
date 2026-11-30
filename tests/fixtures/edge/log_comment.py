import orjson
# TODO sanitize floats before dumping
def dump(x):
    return orjson.dumps({"v": x})
