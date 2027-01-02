import json
import sys
import urllib.request

URL = "http://rates.internal.invalid/v1/latest?base=USD"

with urllib.request.urlopen(URL, timeout=5) as response:
    print(json.load(response)["rates"][sys.argv[1]])
