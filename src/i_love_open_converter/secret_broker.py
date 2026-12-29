from __future__ import annotations

import ctypes
import hashlib
import json
import os
import socket
import stat
import struct
import tempfile
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID


def _windows_last_error() -> int:
    # The Windows API is unavailable on Linux, where the published images run.
    return int(getattr(ctypes, "get_last_error")())  # noqa: B009


MAX_PENDING_CREDENTIALS = 128
MAX_CREDENTIAL_PAYLOAD_BYTES = 32 * 1024
DEFAULT_CREDENTIAL_TTL_SECONDS = 15 * 60
_REQUEST_SIZE = 36
_RESPONSE_LENGTH = struct.Struct("!I")
_WINDOWS_PIPE_BUFFER_BYTES = 64 * 1024

_TOKEN_QUERY = 0x0008
_TOKEN_USER_CLASS = 1
_PIPE_ACCESS_DUPLEX = 0x00000003
_FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
_PIPE_NOWAIT = 0x00000001
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_OPEN_EXISTING = 3
_ERROR_PIPE_CONNECTED = 535
_ERROR_PIPE_LISTENING = 536
_ERROR_NO_DATA = 232
_ERROR_MORE_DATA = 234
_ERROR_BROKEN_PIPE = 109
_ERROR_FILE_NOT_FOUND = 2
_ERROR_PIPE_BUSY = 231
_ERROR_SEM_TIMEOUT = 121
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD),
        ("security_descriptor", wintypes.LPVOID),
        ("inherit_handle", wintypes.BOOL),
    ]


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("sid", wintypes.LPVOID), ("attributes", wintypes.DWORD)]


class _TokenUser(ctypes.Structure):
    _fields_ = [("user", _SidAndAttributes)]


class CredentialBrokerError(RuntimeError):
    """A safe, password-free credential broker failure."""


class CredentialCapacityError(CredentialBrokerError):
    """The in-memory broker already has its maximum number of pending jobs."""


def credential_socket_path(data_dir: Path) -> Path:
    configured = os.getenv("PDF_CREDENTIAL_SOCKET")
    if configured:
        return Path(configured)
    data_key = hashlib.sha256(os.fsencode(data_dir.resolve())).hexdigest()[:16]
    if os.name == "nt" and not hasattr(socket, "AF_UNIX"):
        return Path(rf"\\.\pipe\LOCAL\ilo-pdf-{data_key}")
    return Path(tempfile.gettempdir()) / f"ilo-pdf-{data_key}" / "broker.sock"


def remove_legacy_password_sidecars(jobs_dir: Path) -> int:
    """Remove old plaintext worker handoffs without reading or following them."""
    removed = 0
    try:
        directories = tuple(jobs_dir.iterdir())
    except FileNotFoundError:
        return 0
    except OSError:
        raise RuntimeError("Could not inspect legacy PDF credential files.") from None
    for job_dir in directories:
        if job_dir.is_symlink() or not job_dir.is_dir():
            continue
        try:
            UUID(job_dir.name)
        except ValueError:
            continue
        legacy_secret = job_dir / "secret"
        try:
            file_stat = legacy_secret.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            raise RuntimeError("Could not inspect a legacy PDF credential file.") from None
        if not (stat.S_ISREG(file_stat.st_mode) or stat.S_ISLNK(file_stat.st_mode)):
            continue
        try:
            legacy_secret.unlink()
        except OSError:
            raise RuntimeError("Could not remove a legacy PDF credential file.") from None
        removed += 1
    return removed


class CredentialBroker:
    """One-time in-memory handoff from the web process to its isolated worker."""

    def __init__(
        self,
        socket_path: Path,
        *,
        ttl_seconds: float = DEFAULT_CREDENTIAL_TTL_SECONDS,
        max_entries: int = MAX_PENDING_CREDENTIALS,
    ) -> None:
        self.socket_path = socket_path
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: dict[str, tuple[float, bytes]] = {}
        self._entries_lock = threading.Lock()
        self._stop = threading.Event()
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._socket_identity: tuple[int, int] | None = None
        self._windows_pipe_mode = os.name == "nt" and not hasattr(socket, "AF_UNIX")
        self._windows_pipe_ready = threading.Event()
        self._windows_pipe_start_failed = False

    def start(self) -> None:
        if self._windows_pipe_mode:
            self._thread = threading.Thread(
                target=self._serve_windows_named_pipe,
                name="pdf-credential-broker",
                daemon=True,
            )
            self._thread.start()
            if not self._windows_pipe_ready.wait(timeout=3) or self._windows_pipe_start_failed:
                self.close()
                raise RuntimeError("Could not start the local PDF credential broker.") from None
            return
        if not hasattr(socket, "AF_UNIX"):
            return
        self._prepare_socket_directory()
        self._remove_stale_socket()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(os.fspath(self.socket_path))
            socket_stat = self.socket_path.lstat()
            self._socket_identity = (socket_stat.st_dev, socket_stat.st_ino)
            if os.name != "nt":
                os.chmod(self.socket_path, 0o600)
            server.listen(8)
            server.settimeout(0.25)
        except OSError:
            server.close()
            self._unlink_socket_if_owned()
            raise RuntimeError("Could not start the local PDF credential broker.") from None
        self._server = server
        self._thread = threading.Thread(
            target=self._serve, name="pdf-credential-broker", daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._windows_pipe_mode and self._thread is not None:
            _wake_windows_named_pipe(self.socket_path)
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        if not self._windows_pipe_mode:
            self._unlink_socket_if_owned()
        with self._entries_lock:
            self._entries.clear()

    def register(self, job_id: str, credentials: dict[str, Any]) -> None:
        try:
            normalized_id = str(UUID(job_id))
        except ValueError as exc:
            raise CredentialBrokerError("Invalid local credential request.") from exc
        if not self._thread or not self._thread.is_alive():
            raise CredentialBrokerError("The local PDF credential broker is unavailable.")
        if not isinstance(credentials, dict) or set(credentials) - {"password", "pdf_passwords"}:
            raise CredentialBrokerError("Invalid local credential request.")
        password = credentials.get("password")
        passwords = credentials.get("pdf_passwords")
        if password is not None and not isinstance(password, str):
            raise CredentialBrokerError("Invalid local credential request.")
        if passwords is not None and (
            not isinstance(passwords, list) or any(not isinstance(item, str) for item in passwords)
        ):
            raise CredentialBrokerError("Invalid local credential request.")
        payload = json.dumps(credentials, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if not payload or len(payload) > MAX_CREDENTIAL_PAYLOAD_BYTES:
            raise CredentialBrokerError("Invalid local credential request.")
        expires_at = time.monotonic() + self.ttl_seconds
        with self._entries_lock:
            self._purge_expired_locked()
            if normalized_id not in self._entries and len(self._entries) >= self.max_entries:
                raise CredentialCapacityError("The local PDF credential broker is full.")
            self._entries[normalized_id] = (expires_at, payload)

    def discard(self, job_id: str) -> None:
        with self._entries_lock:
            self._entries.pop(job_id, None)

    def _prepare_socket_directory(self) -> None:
        parent = self.socket_path.parent
        try:
            parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            parent_stat = parent.lstat()
            if not stat.S_ISDIR(parent_stat.st_mode):
                raise RuntimeError("The local PDF credential socket directory is unsafe.")
            if os.name != "nt":
                if hasattr(os, "getuid") and parent_stat.st_uid != os.getuid():
                    raise RuntimeError("The local PDF credential socket directory is unsafe.")
                os.chmod(parent, 0o700)
            if len(os.fsencode(self.socket_path)) > 100:
                raise RuntimeError("The local PDF credential socket path is too long.")
        except OSError:
            raise RuntimeError("Could not prepare the local PDF credential socket.") from None

    def _remove_stale_socket(self) -> None:
        try:
            socket_stat = self.socket_path.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISSOCK(socket_stat.st_mode):
            raise RuntimeError("The local PDF credential socket path is unsafe.")
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.settimeout(0.2)
        try:
            probe.connect(os.fspath(self.socket_path))
        except ConnectionRefusedError, FileNotFoundError:
            self.socket_path.unlink()
        except OSError:
            raise RuntimeError("Could not verify the local PDF credential socket.") from None
        else:
            raise RuntimeError("A local PDF credential broker is already running.")
        finally:
            probe.close()

    def _unlink_socket_if_owned(self) -> None:
        try:
            socket_stat = self.socket_path.lstat()
        except FileNotFoundError:
            return
        if stat.S_ISSOCK(socket_stat.st_mode):
            identity = (socket_stat.st_dev, socket_stat.st_ino)
            if identity != self._socket_identity:
                return
            try:
                self.socket_path.unlink()
            except OSError:
                pass
            self._socket_identity = None

    def _purge_expired_locked(self) -> None:
        now = time.monotonic()
        expired = [job_id for job_id, (expires_at, _) in self._entries.items() if expires_at <= now]
        for job_id in expired:
            self._entries.pop(job_id, None)

    def _purge_expired(self) -> None:
        with self._entries_lock:
            self._purge_expired_locked()

    def _take(self, job_id: str) -> bytes | None:
        with self._entries_lock:
            self._purge_expired_locked()
            entry = self._entries.pop(job_id, None)
        return None if entry is None else entry[1]

    def _serve(self) -> None:
        server = self._server
        if server is None:
            return
        while not self._stop.is_set():
            try:
                connection, _ = server.accept()
            except TimeoutError:
                with self._entries_lock:
                    self._purge_expired_locked()
                continue
            except OSError:
                if self._stop.is_set():
                    return
                continue
            with connection:
                try:
                    connection.settimeout(1)
                    job_bytes = _receive_exactly(connection, _REQUEST_SIZE)
                    normalized_id = str(UUID(job_bytes.decode("ascii")))
                    payload = self._take(normalized_id) or b""
                    if len(payload) > MAX_CREDENTIAL_PAYLOAD_BYTES:
                        payload = b""
                    connection.sendall(_RESPONSE_LENGTH.pack(len(payload)) + payload)
                except OSError, UnicodeDecodeError, ValueError, struct.error:
                    continue

    def _serve_windows_named_pipe(self) -> None:
        while not self._stop.is_set():
            try:
                pipe = _create_windows_named_pipe(self.socket_path)
            except Exception:
                if not self._windows_pipe_ready.is_set():
                    self._windows_pipe_start_failed = True
                    self._windows_pipe_ready.set()
                return
            self._windows_pipe_ready.set()
            try:
                if not _connect_windows_named_pipe(pipe, self._stop, self._purge_expired):
                    continue
                try:
                    job_bytes = _read_windows_pipe_exactly(pipe, _REQUEST_SIZE, 1, self._stop)
                    normalized_id = str(UUID(job_bytes.decode("ascii")))
                    payload = self._take(normalized_id) or b""
                    if len(payload) > MAX_CREDENTIAL_PAYLOAD_BYTES:
                        payload = b""
                    _write_windows_pipe_all(pipe, _RESPONSE_LENGTH.pack(len(payload)) + payload, 1)
                    if _read_windows_pipe_exactly(pipe, 1, 1, self._stop) != b"\x01":
                        continue
                except OSError, TimeoutError, UnicodeDecodeError, ValueError, struct.error:
                    pass
            finally:
                _disconnect_windows_named_pipe(pipe)


@lru_cache(maxsize=1)
def _windows_api():
    if os.name != "nt" or not hasattr(ctypes, "WinDLL"):
        raise OSError("Windows named pipes are unavailable.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL
    advapi.ConvertSidToStringSidW.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    advapi.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    kernel.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_SecurityAttributes),
    ]
    kernel.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel.ConnectNamedPipe.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
    kernel.ConnectNamedPipe.restype = wintypes.BOOL
    kernel.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
    kernel.DisconnectNamedPipe.restype = wintypes.BOOL
    kernel.ReadFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    kernel.ReadFile.restype = wintypes.BOOL
    kernel.WriteFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    kernel.WriteFile.restype = wintypes.BOOL
    kernel.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
    kernel.WaitNamedPipeW.restype = wintypes.BOOL
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.SetNamedPipeHandleState.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
        wintypes.LPVOID,
    ]
    kernel.SetNamedPipeHandleState.restype = wintypes.BOOL
    return kernel, advapi


def _current_user_sid(kernel, advapi) -> str:
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise OSError(_windows_last_error(), "Could not read the local user identity.")
    try:
        required = wintypes.DWORD()
        advapi.GetTokenInformation(token, _TOKEN_USER_CLASS, None, 0, ctypes.byref(required))
        token_buffer = ctypes.create_string_buffer(required.value)
        if not advapi.GetTokenInformation(
            token,
            _TOKEN_USER_CLASS,
            token_buffer,
            required.value,
            ctypes.byref(required),
        ):
            raise OSError(_windows_last_error(), "Could not read the local user identity.")
        token_user = ctypes.cast(token_buffer, ctypes.POINTER(_TokenUser)).contents
        sid_string = wintypes.LPWSTR()
        if not advapi.ConvertSidToStringSidW(token_user.user.sid, ctypes.byref(sid_string)):
            raise OSError(_windows_last_error(), "Could not restrict the local credential pipe.")
        try:
            value = sid_string.value
            if value is None:
                raise OSError("The local user identity SID was empty.")
            return value
        finally:
            kernel.LocalFree(ctypes.cast(sid_string, wintypes.HLOCAL))
    finally:
        kernel.CloseHandle(token)


def _create_windows_named_pipe(socket_path: Path) -> int:
    kernel, advapi = _windows_api()
    security_descriptor = wintypes.LPVOID()
    user_sid = _current_user_sid(kernel, advapi)
    sddl = f"D:P(A;;GA;;;{user_sid})"
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, ctypes.byref(security_descriptor), None
    ):
        raise OSError(_windows_last_error(), "Could not restrict the local credential pipe.")
    try:
        attributes = _SecurityAttributes(
            ctypes.sizeof(_SecurityAttributes), security_descriptor, False
        )
        handle = kernel.CreateNamedPipeW(
            os.fspath(socket_path),
            _PIPE_ACCESS_DUPLEX | _FILE_FLAG_FIRST_PIPE_INSTANCE,
            _PIPE_NOWAIT | _PIPE_REJECT_REMOTE_CLIENTS,
            1,
            _WINDOWS_PIPE_BUFFER_BYTES,
            _WINDOWS_PIPE_BUFFER_BYTES,
            50,
            ctypes.byref(attributes),
        )
        if handle == _INVALID_HANDLE_VALUE:
            raise OSError(_windows_last_error(), "Could not create the local credential pipe.")
        return int(handle)
    finally:
        kernel.LocalFree(ctypes.cast(security_descriptor, wintypes.HLOCAL))


def _connect_windows_named_pipe(
    pipe: int, stop: threading.Event, on_idle: Callable[[], None]
) -> bool:
    kernel, _ = _windows_api()
    while not stop.is_set():
        if kernel.ConnectNamedPipe(pipe, None):
            return True
        error = _windows_last_error()
        if error == _ERROR_PIPE_CONNECTED:
            return True
        if error != _ERROR_PIPE_LISTENING:
            return False
        on_idle()
        stop.wait(0.02)
    return False


def _disconnect_windows_named_pipe(pipe: int) -> None:
    kernel, _ = _windows_api()
    kernel.DisconnectNamedPipe(pipe)
    kernel.CloseHandle(pipe)


def _read_windows_pipe_exactly(
    pipe: int, size: int, timeout: float, stop: threading.Event | None = None
) -> bytes:
    kernel, _ = _windows_api()
    deadline = time.monotonic() + timeout
    chunks = bytearray()
    while len(chunks) < size:
        if stop is not None and stop.is_set():
            raise ConnectionError("Credential pipe is shutting down.")
        remaining = size - len(chunks)
        buffer = ctypes.create_string_buffer(remaining)
        received = wintypes.DWORD()
        if kernel.ReadFile(pipe, buffer, remaining, ctypes.byref(received), None):
            if received.value:
                chunks.extend(buffer.raw[: received.value])
                continue
        else:
            error = _windows_last_error()
            if error == _ERROR_BROKEN_PIPE:
                raise ConnectionError("Credential pipe client disconnected.")
            if error not in {_ERROR_NO_DATA, _ERROR_PIPE_LISTENING, _ERROR_MORE_DATA}:
                raise OSError(error, "Could not read the local credential pipe.")
            if error == _ERROR_MORE_DATA and received.value:
                chunks.extend(buffer.raw[: received.value])
                continue
        if time.monotonic() >= deadline:
            raise TimeoutError("Local credential pipe request expired.")
        time.sleep(0.01)
    return bytes(chunks)


def _write_windows_pipe_all(pipe: int, data: bytes, timeout: float) -> None:
    kernel, _ = _windows_api()
    deadline = time.monotonic() + timeout
    sent = 0
    while sent < len(data):
        buffer = ctypes.create_string_buffer(data[sent:])
        written = wintypes.DWORD()
        if kernel.WriteFile(pipe, buffer, len(data) - sent, ctypes.byref(written), None):
            sent += written.value
            continue
        error = _windows_last_error()
        if error == _ERROR_BROKEN_PIPE:
            raise ConnectionError("Credential pipe client disconnected.")
        if error != _ERROR_NO_DATA or time.monotonic() >= deadline:
            raise OSError(error, "Could not write the local credential pipe.")
        time.sleep(0.01)


def _open_windows_named_pipe(socket_path: Path, timeout: float) -> int:
    kernel, _ = _windows_api()
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("The local PDF credential pipe is unavailable.")
        wait_ms = max(1, min(100, int(remaining * 1000)))
        if not kernel.WaitNamedPipeW(os.fspath(socket_path), wait_ms):
            error = _windows_last_error()
            if error in {_ERROR_FILE_NOT_FOUND, _ERROR_PIPE_BUSY, _ERROR_SEM_TIMEOUT}:
                time.sleep(0.01)
                continue
            raise OSError(error, "The local PDF credential pipe is unavailable.")
        pipe = kernel.CreateFileW(
            os.fspath(socket_path),
            _GENERIC_READ | _GENERIC_WRITE,
            0,
            None,
            _OPEN_EXISTING,
            0,
            None,
        )
        if pipe == _INVALID_HANDLE_VALUE:
            error = _windows_last_error()
            if error in {_ERROR_FILE_NOT_FOUND, _ERROR_PIPE_BUSY, _ERROR_SEM_TIMEOUT}:
                time.sleep(0.01)
                continue
            raise OSError(error, "The local PDF credential pipe is unavailable.")
        mode = wintypes.DWORD(_PIPE_NOWAIT)
        if not kernel.SetNamedPipeHandleState(pipe, ctypes.byref(mode), None, None):
            kernel.CloseHandle(pipe)
            raise OSError(_windows_last_error(), "The local PDF credential pipe is unavailable.")
        return int(pipe)


def _request_windows_named_pipe(socket_path: Path, job_id: str, timeout: float) -> bytes | None:
    kernel, _ = _windows_api()
    pipe = _open_windows_named_pipe(socket_path, timeout)
    try:
        _write_windows_pipe_all(pipe, job_id.encode("ascii"), timeout)
        header = _read_windows_pipe_exactly(pipe, _RESPONSE_LENGTH.size, timeout)
        payload_size = _RESPONSE_LENGTH.unpack(header)[0]
        if payload_size == 0:
            _write_windows_pipe_all(pipe, b"\x01", timeout)
            return None
        if payload_size > MAX_CREDENTIAL_PAYLOAD_BYTES:
            raise CredentialBrokerError("Invalid local credential response.")
        payload = _read_windows_pipe_exactly(pipe, payload_size, timeout)
        _write_windows_pipe_all(pipe, b"\x01", timeout)
        return payload
    except OSError, TimeoutError:
        raise CredentialBrokerError("The local PDF credential broker is unavailable.") from None
    finally:
        kernel.CloseHandle(pipe)


def _wake_windows_named_pipe(socket_path: Path) -> None:
    kernel, _ = _windows_api()
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        try:
            pipe = _open_windows_named_pipe(socket_path, 0.05)
        except OSError:
            time.sleep(0.02)
            continue
        kernel.CloseHandle(pipe)
        return


def request_credentials(
    socket_path: Path, job_id: str, *, timeout: float = 2.0
) -> dict[str, Any] | None:
    try:
        normalized_id = str(UUID(job_id))
    except ValueError as exc:
        raise CredentialBrokerError("Invalid local credential request.") from exc
    if os.name == "nt" and not hasattr(socket, "AF_UNIX"):
        payload = _request_windows_named_pipe(socket_path, normalized_id, timeout)
        if payload is None:
            return None
    elif not hasattr(socket, "AF_UNIX"):
        return None
    else:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(timeout)
        try:
            client.connect(os.fspath(socket_path))
            client.sendall(normalized_id.encode("ascii"))
            header = _receive_exactly(client, _RESPONSE_LENGTH.size)
            payload_size = _RESPONSE_LENGTH.unpack(header)[0]
            if payload_size == 0:
                return None
            if payload_size > MAX_CREDENTIAL_PAYLOAD_BYTES:
                raise CredentialBrokerError("Invalid local credential response.")
            payload = _receive_exactly(client, payload_size)
        except OSError, TimeoutError:
            raise CredentialBrokerError("The local PDF credential broker is unavailable.") from None
        finally:
            client.close()
    try:
        credentials = json.loads(payload)
    except UnicodeDecodeError, json.JSONDecodeError:
        raise CredentialBrokerError("Invalid local credential response.") from None
    if not isinstance(credentials, dict) or set(credentials) - {"password", "pdf_passwords"}:
        raise CredentialBrokerError("Invalid local credential response.")
    password = credentials.get("password")
    passwords = credentials.get("pdf_passwords")
    if password is not None and not isinstance(password, str):
        raise CredentialBrokerError("Invalid local credential response.")
    if passwords is not None and (
        not isinstance(passwords, list) or any(not isinstance(item, str) for item in passwords)
    ):
        raise CredentialBrokerError("Invalid local credential response.")
    return credentials


def _receive_exactly(connection: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = connection.recv(size - len(chunks))
        if not chunk:
            raise ConnectionError("Incomplete local credential request.")
        chunks.extend(chunk)
    return bytes(chunks)
