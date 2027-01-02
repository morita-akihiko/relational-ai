"""Local Windows credential confirmation. Username/password never enter HTTP UI."""

import ctypes as ct
from ctypes import wintypes as win
import sys
from threading import Lock

_PROMPT_LOCK = Lock()
_CREDUIWIN_GENERIC = 1
_LOGON_INTERACTIVE = 2
_LOGON_PROVIDER_DEFAULT = 0
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1


class WindowsAuthenticationError(ValueError):
    """Windows could not verify the workspace owner's credentials."""


class _CredentialUI(ct.Structure):
    _fields_ = [("cbSize", win.DWORD), ("hwndParent", win.HWND),
                ("message", win.LPCWSTR), ("caption", win.LPCWSTR), ("banner", win.HANDLE)]


def _api(dll, name, argument_types, result_type=win.BOOL):
    function = getattr(dll, name)
    function.argtypes = argument_types
    function.restype = result_type
    return function


def _token_sid(security, kernel, token):
    get_information = _api(security, "GetTokenInformation",
                           [win.HANDLE, ct.c_int, ct.c_void_p, win.DWORD, ct.POINTER(win.DWORD)])
    length = win.DWORD()
    get_information(token, _TOKEN_USER, None, 0, ct.byref(length))
    if not length.value:
        raise WindowsAuthenticationError("Could not read the Windows account.")
    buffer = ct.create_string_buffer(length.value)
    if not get_information(token, _TOKEN_USER, buffer, length, ct.byref(length)):
        raise WindowsAuthenticationError("Could not read the Windows account.")
    # TOKEN_USER starts with SID_AND_ATTRIBUTES; its first member is the SID pointer.
    sid = ct.cast(buffer, ct.POINTER(ct.c_void_p))[0]
    to_text = _api(security, "ConvertSidToStringSidW", [ct.c_void_p, ct.POINTER(ct.c_void_p)])
    output = ct.c_void_p()
    if not to_text(sid, ct.byref(output)):
        raise WindowsAuthenticationError("Could not read the Windows account.")
    try:
        return ct.wstring_at(output)
    finally:
        _api(kernel, "LocalFree", [ct.c_void_p], ct.c_void_p)(output)


def _require_owner_sid(current_sid: str, verified_sid: str) -> str:
    if current_sid != verified_sid:
        raise WindowsAuthenticationError("Use the Windows account running this app.")
    return current_sid


def _prompt_and_log_on() -> str:
    ui = ct.WinDLL("credui", use_last_error=True)
    security = ct.WinDLL("advapi32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    ole = ct.WinDLL("ole32", use_last_error=True)
    pointer = ct.POINTER
    prompt = _api(ui, "CredUIPromptForWindowsCredentialsW", [
        pointer(_CredentialUI), win.DWORD, pointer(win.DWORD), ct.c_void_p, win.DWORD,
        pointer(ct.c_void_p), pointer(win.DWORD), pointer(win.BOOL), win.DWORD,
    ], win.DWORD)
    unpack = _api(ui, "CredUnPackAuthenticationBufferW", [
        win.DWORD, ct.c_void_p, win.DWORD, win.LPWSTR, pointer(win.DWORD),
        win.LPWSTR, pointer(win.DWORD), win.LPWSTR, pointer(win.DWORD),
    ])
    log_on = _api(security, "LogonUserW", [
        win.LPCWSTR, win.LPCWSTR, win.LPCWSTR, win.DWORD, win.DWORD, pointer(win.HANDLE),
    ])
    open_process = _api(security, "OpenProcessToken", [win.HANDLE, win.DWORD, pointer(win.HANDLE)])
    get_process = _api(kernel, "GetCurrentProcess", [], win.HANDLE)
    close = _api(kernel, "CloseHandle", [win.HANDLE])
    free = _api(ole, "CoTaskMemFree", [ct.c_void_p], None)
    current, verified = win.HANDLE(), win.HANDLE()
    packed, packed_size = ct.c_void_p(), win.DWORD()
    package = win.DWORD()
    username, domain, password = (ct.create_unicode_buffer(1024) for _ in range(3))
    user_size, domain_size, password_size = (win.DWORD(len(username)) for _ in range(3))
    info = _CredentialUI(ct.sizeof(_CredentialUI), None,
                         "Confirm the Windows account running the local MVP4.1 app.",
                         "MVP4.1 · Unlock synthetic workspace", None)
    try:
        result = prompt(ct.byref(info), 0, ct.byref(package), None, 0,
                        ct.byref(packed), ct.byref(packed_size), None, _CREDUIWIN_GENERIC)
        if result != 0:
            raise WindowsAuthenticationError("Windows verification was cancelled or failed.")
        if not unpack(0, packed, packed_size, username, ct.byref(user_size),
                      domain, ct.byref(domain_size), password, ct.byref(password_size)):
            raise WindowsAuthenticationError("Windows could not read the supplied credentials.")
        account = username.value
        authority = domain.value or ("." if "@" not in account else None)
        if "\\" in account:
            authority, account = account.split("\\", 1)
        if password[0] == "\0" or not log_on(account, authority, password, _LOGON_INTERACTIVE,
                                        _LOGON_PROVIDER_DEFAULT, ct.byref(verified)):
            raise WindowsAuthenticationError("Windows rejected the account credentials.")
        if not open_process(get_process(), _TOKEN_QUERY, ct.byref(current)):
            raise WindowsAuthenticationError("Could not verify the local Windows account.")
        return _require_owner_sid(_token_sid(security, kernel, current), _token_sid(security, kernel, verified))
    finally:
        ct.memset(password, 0, ct.sizeof(password))
        if packed:
            ct.memset(packed, 0, packed_size.value)
            free(packed)
        for token in (verified, current):
            if token:
                close(token)


def confirm_windows_owner() -> str:
    if sys.platform != "win32":
        raise WindowsAuthenticationError("Windows desktop authentication is required.")
    if not _PROMPT_LOCK.acquire(blocking=False):
        raise WindowsAuthenticationError("A Windows verification prompt is already open.")
    try:
        return _prompt_and_log_on()
    except (AttributeError, OSError) as exc:
        raise WindowsAuthenticationError("Windows verification is unavailable.") from exc
    finally:
        _PROMPT_LOCK.release()
