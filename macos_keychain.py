"""Keep the key for local credential encryption in the user's macOS login keychain."""
import ctypes
from functools import lru_cache

from domain import ValidationError


SERVICE = b'Gaoxu.CreatorWorkbench'
ACCOUNT = b'workbench-local-encryption'
PREFIX = 'macos-keychain:'
NOT_FOUND = -25300
DUPLICATE_ITEM = -25299
ERROR = '无法访问 macOS 钥匙串中的工作台密钥，请解锁钥匙串或在设置中重新填写连接凭据。'


@lru_cache(maxsize=1)
def _security_framework():
    security = ctypes.CDLL('/System/Library/Frameworks/Security.framework/Security')
    identity = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p]
    security.SecKeychainFindGenericPassword.argtypes = identity + [
        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    security.SecKeychainAddGenericPassword.argtypes = identity + [
        ctypes.c_uint32, ctypes.c_char_p, ctypes.c_void_p]
    security.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    return security


def _key(create):
    from cryptography.fernet import Fernet

    security = _security_framework()
    query = (None, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT)
    length, data = ctypes.c_uint32(), ctypes.c_void_p()
    found = security.SecKeychainFindGenericPassword(*query, ctypes.byref(length), ctypes.byref(data), None)
    if found == 0:
        try:
            return ctypes.string_at(data, length.value)
        finally:
            security.SecKeychainItemFreeContent(None, data)
    if found != NOT_FOUND or not create:
        raise ValidationError(ERROR)
    key = Fernet.generate_key()
    result = security.SecKeychainAddGenericPassword(*query, len(key), key, None)
    if result == DUPLICATE_ITEM:
        return _key(False)
    if result != 0:
        raise ValidationError(ERROR)
    return key


def protect(value, decrypt=False):
    from cryptography.fernet import Fernet, InvalidToken

    if decrypt and not value.startswith(PREFIX):
        raise ValidationError('这份加密凭据来自其他系统，请在工作台设置中重新填写连接凭据。')
    try:
        cipher = Fernet(_key(create=not decrypt))
        if decrypt:
            return cipher.decrypt(value[len(PREFIX):]).decode('utf-8')
        return PREFIX + cipher.encrypt(value.encode('utf-8')).decode('ascii')
    except (InvalidToken, OSError, ValueError):
        raise ValidationError(ERROR) from None
