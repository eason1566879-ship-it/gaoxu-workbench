"""Display common Excel numeric formats; signal when the raw value needs review."""
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re


BUILTINS = {0:'General', 1:'0', 2:'0.00', 3:'#,##0', 4:'#,##0.00', 9:'0%', 10:'0.00%',
            14:'m/d/yy', 15:'d-mmm-yy', 16:'d-mmm', 17:'mmm-yy', 18:'h:mm AM/PM',
            19:'h:mm:ss AM/PM', 20:'h:mm', 21:'h:mm:ss', 22:'m/d/yy h:mm', 49:'@'}
DATE_PARTS = re.compile(r'AM/PM|yyyy|yy|mmmm|mmm|mm|m|dd|d|hh|h|ss|s', re.I)


def date_text(number, pattern, date1904):
    if number < 0 or (not date1904 and int(number) == 60):
        raise ValueError()
    epoch = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30 if number >= 61 else 31)
    moment = epoch + timedelta(seconds=float(number * 86400))
    parts = list(DATE_PARTS.finditer(pattern))
    month_names = 'January February March April May June July August September October November December'.split()
    tokens = [part.group().lower() for part in parts]
    output, end = [], 0
    for index, part in enumerate(parts):
        key = tokens[index]
        if key.startswith('y'):
            value = str(moment.year).zfill(4)[-len(key):]
        elif key in ('mmm','mmmm'):
            value = month_names[moment.month-1]
            if key == 'mmm':
                value = value[:3]
        elif key == 'am/pm':
            value = 'AM' if moment.hour < 12 else 'PM'
        else:
            minute = (index > 0 and tokens[index-1].startswith('h')) or (index+1 < len(tokens) and tokens[index+1].startswith('s'))
            numbers = {'d':moment.day,'m':moment.minute if minute else moment.month,
                       'h':(moment.hour % 12 or 12) if 'am/pm' in tokens else moment.hour,'s':moment.second}
            value = str(numbers[key[0]]).zfill(len(key))
        output.extend((pattern[end:part.start()],value))
        end = part.end()
    return ''.join(output) + pattern[end:]


def display_number(raw, pattern, date1904):
    if pattern in ('General', '@'):
        return raw, True
    try:
        value = Decimal(raw)
        if not value.is_finite() or abs(value.adjusted()) > 100:
            return raw, False
        if (DATE_PARTS.search(pattern) and not re.search(r'd{3,}|y{5,}|m{5,}|h{3,}|s{3,}',pattern,re.I)
                and re.fullmatch(r'[ ./,:年月日时分秒-]*', DATE_PARTS.sub('',pattern))):
            return date_text(value, pattern, date1904), True
        numeric = re.fullmatch(r'(#,##0|0{1,30})(?:\.(0{1,15}))?(%)?',pattern)
        if numeric:
            digits = len(numeric[2] or '')
            magnitude = abs(value) * (100 if numeric[3] else 1)
            rounded = magnitude.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
            integer, dot, fraction = format(rounded, 'f').partition('.')
            integer = format(int(integer), ',') if ',' in numeric[1] else integer.zfill(len(numeric[1]))
            return ('-' if value < 0 else '') + integer + dot + fraction + (numeric[3] or ''), True
    except (ArithmeticError, ValueError, OverflowError):
        pass
    return raw, False
