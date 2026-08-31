import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import Test.test_screen_eyes as t

print("file", t.__file__)
print("root", t._ROOT)
p = os.path.join(t._ROOT, "templates", "index.html")
print("html", p)
h = open(p, encoding="utf-8").read()
print("phrase", "does not need a video file" in h)
print("video file", "video file" in h)
i = h.find('id="watch-picker"')
print(repr(h[i:i + 420]))
