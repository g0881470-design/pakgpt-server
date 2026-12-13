"""Shared outbound HTTP client — PakGPT server.

Why this exists: the sandbox/VM egress goes through a proxy whose
`no_proxy` list contains bracketed IPv6 entries (`[::1]`) that httpx's
own env parsing rejects ("Invalid port: ':1]'"), and the proxy does TLS
interception with a custom CA bundle. So this client:
  - takes the proxy URL from the environment explicitly,
  - disables httpx's env parsing (trust_env=False),
  - verifies TLS against SSL_CERT_FILE when set, else the default bundle.
On a normal host (Render/Cloud Run) there is no proxy env and no custom
CA, so this degrades to a plain direct client. No credential is ever
logged: the proxy URL (which may contain auth) is only passed to httpx.
"""
import os
import ssl

import httpx


def _verify_context():
    """TLS verification: the sandbox CA bundle when set, else defaults."""
    cafile = os.environ.get("SSL_CERT_FILE")
    if cafile:
        return ssl.create_default_context(cafile=cafile)
    return True


def make_client(timeout: float, follow_redirects: bool = True,
                use_proxy: bool = True) -> httpx.Client:
    """use_proxy=False for localhost targets (probes, tests): the egress
    proxy must never see loopback traffic."""
    proxy = None
    if use_proxy:
        proxy = (
            os.environ.get("https_proxy")
            or os.environ.get("HTTPS_PROXY")
            or os.environ.get("http_proxy")
            or os.environ.get("HTTP_PROXY")
        )
    return httpx.Client(
        timeout=timeout,
        follow_redirects=follow_redirects,
        proxy=proxy or None,
        trust_env=False,
        verify=_verify_context(),
    )
