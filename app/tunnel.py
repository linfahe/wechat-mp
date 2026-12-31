"""Lightweight standard-library manager for ngrok HTTP tunnels."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from app.config import NgrokSettings, resolve_local_host


URL_RE = re.compile(r"https?://[^\s\"'<>]+")
IGNORED_URL_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "ngrok.com/docs")


@dataclass(frozen=True)
class TunnelResult:
    ok: bool
    public_url: str = ""
    inspect_url: str = ""
    error: str = ""
    command: tuple[str, ...] = ()


def redact_secrets(text: str, secrets: Iterable[str]) -> str:
    redacted = text
    for secret in secrets:
        cleaned = secret.strip()
        if cleaned:
            redacted = redacted.replace(cleaned, "***")
    return redacted


def parse_ngrok_log_line(line: str) -> dict[str, str]:
    """Extract tunnel URL, inspect URL, or error from one ngrok output line."""

    stripped = line.strip()
    if not stripped:
        return {}
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            result: dict[str, str] = {}
            msg = str(payload.get("msg") or "")
            url = str(payload.get("url") or "").strip()
            addr = str(payload.get("addr") or "").strip()
            lvl = str(payload.get("lvl") or "").lower()
            err = payload.get("err")
            if msg == "started tunnel" and url.startswith(("http://", "https://")):
                result["public_url"] = url
            if msg == "starting web service" and addr:
                result["inspect_url"] = addr if addr.startswith(("http://", "https://")) else f"http://{addr}"
            if err and (lvl in {"eror", "error", "crit"} or msg in {"command failed", "session closing"}):
                result["error"] = str(err).strip()
                result["error_structured"] = "1"
            return result

    if stripped.startswith("ERROR:"):
        detail = stripped.removeprefix("ERROR:").strip()
        if detail and not detail.startswith("https://ngrok.com/docs/"):
            return {"error": detail}

    for match in URL_RE.findall(stripped):
        candidate = match.rstrip(".,);")
        if any(ignored in candidate for ignored in IGNORED_URL_HOSTS):
            continue
        if candidate.startswith(("https://", "http://")):
            return {"public_url": candidate}
    return {}


def fetch_tunnels_from_api(
    api_url: str,
    timeout: float = 1.5,
    opener: Callable[..., Any] = urlopen,
) -> str | None:
    """Fallback lookup against ngrok's local inspect HTTP API."""

    if not api_url:
        return None
    request = Request(api_url, method="GET")
    try:
        with opener(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    tunnels = payload.get("tunnels")
    if not isinstance(tunnels, list):
        return None
    urls = [
        str(item.get("public_url") or "").strip()
        for item in tunnels
        if isinstance(item, dict) and str(item.get("public_url") or "").startswith(("http://", "https://"))
    ]
    for url in urls:
        if url.startswith("https://"):
            return url
    return urls[0] if urls else None


def resolve_ngrok_binary(binary: str) -> str | None:
    candidate = Path(binary)
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return shutil.which(binary)


class NgrokTunnel:
    """Manages a single ngrok HTTP tunnel subprocess for a local port."""

    def __init__(
        self,
        config: NgrokSettings,
        *,
        popen_factory: Callable[..., Any] = subprocess.Popen,
        api_opener: Callable[..., Any] = urlopen,
    ):
        self.config = config
        self._popen_factory = popen_factory
        self._api_opener = api_opener
        self._process: Any = None
        self._reader: threading.Thread | None = None
        self._lock = threading.Lock()
        self._ready_event = threading.Event()
        self._temp_config_path: Path | None = None
        self._has_structured_error: bool = False
        self.public_url: str = ""
        self.inspect_url: str = ""
        self.last_error: str = ""
        self.target: tuple[str, int] | None = None

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _create_isolated_config(self) -> Path:
        """Create a secret-free minimal ngrok v3 config so NGROK_AUTHTOKEN env overrides global ngrok.yml."""

        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="wechat-mp-ngrok-",
            suffix=".yml",
            delete=False,
        )
        with handle:
            handle.write('version: "3"\n')
        path = Path(handle.name)
        self._temp_config_path = path
        return path

    def _cleanup_temp_config(self) -> None:
        temp_path = self._temp_config_path
        self._temp_config_path = None
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def build_command(
        self,
        target_host: str,
        target_port: int,
        binary_path: str | None = None,
        config_path: str | None = None,
    ) -> list[str]:
        executable = binary_path or self.config.binary
        target_addr = f"{resolve_local_host(target_host)}:{target_port}"
        command = [
            executable,
            "http",
            target_addr,
            "--log",
            "stdout",
            "--log-format",
            "json",
        ]
        effective_config = config_path if config_path is not None else self.config.config_path
        if effective_config:
            command.extend(["--config", effective_config])
        if self.config.url:
            command.extend(["--url", self.config.url])
        if self.config.pooling_enabled:
            command.append("--pooling-enabled")
        return command

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        if self.config.authtoken:
            env["NGROK_AUTHTOKEN"] = self.config.authtoken
        return env

    def _read_output(self, stream: Any) -> None:
        secrets = [self.config.authtoken] if self.config.authtoken else []
        try:
            for raw_line in stream:
                line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else str(raw_line)
                parsed = parse_ngrok_log_line(line)
                if not parsed:
                    continue
                with self._lock:
                    if parsed.get("inspect_url"):
                        self.inspect_url = parsed["inspect_url"]
                    if parsed.get("public_url"):
                        if not self.public_url or parsed["public_url"].startswith("https://"):
                            self.public_url = parsed["public_url"]
                        self._ready_event.set()
                    if parsed.get("error"):
                        is_structured = bool(parsed.get("error_structured"))
                        if is_structured or not self._has_structured_error:
                            self.last_error = redact_secrets(parsed["error"], secrets)
                            if is_structured:
                                self._has_structured_error = True
        except OSError:
            return
        finally:
            self._ready_event.set()

    def _effective_api_url(self) -> str:
        with self._lock:
            inspect_url = self.inspect_url
        if inspect_url:
            return f"{inspect_url.rstrip('/')}/api/tunnels"
        return self.config.api_url

    def start(self, target_host: str, target_port: int) -> TunnelResult:
        self.stop()
        binary_path = resolve_ngrok_binary(self.config.binary)
        if binary_path is None:
            return TunnelResult(
                ok=False,
                error=(
                    f"找不到 ngrok 可执行文件 ({self.config.binary!r})。"
                    "请先安装 ngrok，或在 .env 中设置 NGROK_BIN / NGROK_ENABLED=0"
                ),
            )

        effective_config = self.config.config_path
        if not effective_config and self.config.authtoken:
            effective_config = str(self._create_isolated_config())

        command = self.build_command(
            target_host,
            target_port,
            binary_path=binary_path,
            config_path=effective_config,
        )
        self.public_url = ""
        self.inspect_url = ""
        self.last_error = ""
        self._has_structured_error = False
        self._ready_event.clear()

        try:
            process = self._popen_factory(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=self._build_env(),
            )
        except OSError as exc:
            self._cleanup_temp_config()
            return TunnelResult(
                ok=False,
                error=f"启动 ngrok 失败: {exc}",
                command=tuple(command),
            )

        self._process = process
        self.target = (resolve_local_host(target_host), target_port)
        if process.stdout is not None:
            self._reader = threading.Thread(
                target=self._read_output,
                args=(process.stdout,),
                daemon=True,
                name="ngrok-log-reader",
            )
            self._reader.start()

        deadline = time.monotonic() + max(self.config.timeout, 0.5)
        next_api_poll = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            with self._lock:
                public_url = self.public_url
                inspect_url = self.inspect_url
                last_error = self.last_error
            if public_url:
                return TunnelResult(
                    ok=True,
                    public_url=public_url,
                    inspect_url=inspect_url,
                    command=tuple(command),
                )
            if process.poll() is not None:
                if self._reader is not None:
                    self._reader.join(timeout=0.5)
                with self._lock:
                    public_url = self.public_url
                    inspect_url = self.inspect_url
                    last_error = self.last_error
                if public_url:
                    return TunnelResult(
                        ok=True,
                        public_url=public_url,
                        inspect_url=inspect_url,
                        command=tuple(command),
                    )
                message = self._format_error(last_error, process.returncode)
                self.stop()
                return TunnelResult(ok=False, error=message, command=tuple(command))

            now = time.monotonic()
            if now >= next_api_poll:
                api_url = self._effective_api_url()
                discovered = fetch_tunnels_from_api(api_url, opener=self._api_opener)
                if discovered:
                    with self._lock:
                        self.public_url = discovered
                        inspect_url = self.inspect_url
                    return TunnelResult(
                        ok=True,
                        public_url=discovered,
                        inspect_url=inspect_url,
                        command=tuple(command),
                    )
                next_api_poll = now + 0.5

            self._ready_event.wait(timeout=0.1)

        with self._lock:
            last_error = self.last_error
        self.stop()
        timeout_msg = f"等待 ngrok 返回外网地址超时（{self.config.timeout:g}s）"
        if last_error:
            timeout_msg = f"{timeout_msg}: {last_error}"
        return TunnelResult(ok=False, error=timeout_msg, command=tuple(command))

    def _format_error(self, detail: str, returncode: int | None) -> str:
        cleaned = " ".join(line.strip() for line in detail.splitlines() if line.strip())
        if not cleaned:
            return f"ngrok 提前退出（退出码 {returncode}），请检查 ngrok 配置或网络连接"
        if "ERR_NGROK_334" in cleaned:
            return (
                f"{cleaned}（提示：可停止已有 ngrok 进程，或在 .env 中设置 NGROK_POOLING_ENABLED=1）"
            )
        return cleaned

    def stop(self) -> None:
        process = self._process
        self._process = None
        self.target = None
        if process is None:
            self._cleanup_temp_config()
            return
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            except OSError:
                pass
        if self._reader is not None:
            self._reader.join(timeout=1.0)
            self._reader = None
        if process.stdout is not None:
            try:
                process.stdout.close()
            except OSError:
                pass
        self._cleanup_temp_config()
