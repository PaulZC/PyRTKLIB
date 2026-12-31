import sys

sys.path.insert(
    0,
    __import__("os").path.join(
        __import__("os").path.dirname(__import__("os").path.abspath(__file__)),
        "..",
        "..",
        "..",
        "src",
    ),
)
w = int(sys.argv[1])
if w == 0:
    from pyrtklib.rtklib.rcv.ublox import gen_ubx as G
elif w == 1:
    from pyrtklib.rtklib.rcv.skytraq import gen_stq as G
else:
    from pyrtklib.rtklib.rcv.nvs import gen_nvs as G
for line in sys.stdin:
    line = line.rstrip("\n")
    b = G(line)
    print("%d:%s" % (len(b), bytes(b).hex()))
