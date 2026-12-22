"""Les adresses que donne un membre (lien de calendrier, serveur ntfy) : sur le serveur du club, seulement des adresses
publiques d'Internet.

Sans ce contrôle, un membre pourrait faire appeler par le serveur ce qui n'est joignable que de lui-même : ses services
internes (127.0.0.1), le réseau de l'hébergeur, l'adresse 169.254.169.254 qui décrit la machine. Sur une installation
chez soi, un agenda du réseau local reste permis : le contrôle ne s'active qu'au lancement du serveur en ligne.
"""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urljoin, urlsplit

import requests

PUBLIC_ONLY = False      # vrai sur le serveur en ligne (enligne.start_server)
MAX_REDIRECTS = 5


class InternalAddress(ValueError):
    """L'adresse mène à l'intérieur du serveur ou de son réseau."""


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def _allowed() -> set[str]:
    """Les hôtes internes voulus par l'administrateur (un ntfy sur la même machine), dans /etc/default/foulee."""
    return {h.strip().lower() for h in os.environ.get("FOULEE_HOTES_INTERNES", "").split(",") if h.strip()}


def check(url: str) -> None:
    """Refuse (InternalAddress) une adresse qui mène ailleurs que sur Internet. Un nom introuvable passe : l'appel
    lui-même le dira."""
    if not PUBLIC_ONLY:
        return
    host = (urlsplit(url).hostname or "").lower()
    if host in _allowed():
        return
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        return
    if not all(_public(address) for address in found):
        raise InternalAddress("Cette adresse n'est pas une adresse publique d'Internet.")


def get(url: str, **kwargs) -> requests.Response:
    """requests.get, avec le contrôle à chaque redirection (une adresse publique peut renvoyer vers une interne)."""
    if not PUBLIC_ONLY:
        return requests.get(url, **kwargs)
    for _ in range(MAX_REDIRECTS + 1):
        check(url)
        response = requests.get(url, allow_redirects=False, **kwargs)
        target = response.headers.get("location")
        if not (response.is_redirect and target):
            return response
        response.close()
        url = urljoin(url, target)
        if urlsplit(url).scheme not in ("http", "https"):
            raise InternalAddress("Redirection vers une adresse illisible.")
    raise requests.TooManyRedirects("Trop de redirections.")
