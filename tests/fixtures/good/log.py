import math, orjson
def sanitize(x):
    return "NaN" if isinstance(x, float) and math.isnan(x) else x
def dump(x):
    return orjson.dumps({"v": sanitize(x)})
