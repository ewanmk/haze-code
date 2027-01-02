"""ISBN-10 and ISBN-13 checking."""


def normalise(text):
    return "".join(ch for ch in text.upper() if ch not in " -")


def valid_isbn10(code):
    if len(code) != 10 or not code[:9].isdigit() or not (code[9].isdigit() or code[9] == "X"):
        return False
    digits = [int(c) for c in code[:9]] + [10 if code[9] == "X" else int(code[9])]
    return sum(d * (10 - i) for i, d in enumerate(digits)) % 11 == 0


def valid_isbn13(code):
    if len(code) != 13 or not code.isdigit():
        return False
    return sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(code)) % 10 == 0


def is_valid(text):
    code = normalise(text)
    return valid_isbn10(code) or valid_isbn13(code)
