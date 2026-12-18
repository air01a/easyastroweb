"""Client INDI minimal en Python pur (protocole XML 1.7 sur TCP).

Un fil de lecture tient à jour l'état de toutes les propriétés envoyées par
le serveur ; les méthodes `set_*` envoient une nouvelle valeur et
`wait_*` attendent la réponse du pilote. Aucune dépendance hors stdlib.
"""
from __future__ import annotations

import base64
import socket
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from xml.etree.ElementTree import XMLPullParser
from xml.sax.saxutils import escape, quoteattr

from utils.logger import logger

# Bits de DRIVER_INFO.DRIVER_INTERFACE (indibasetypes.h).
INTERFACE_TELESCOPE = 1 << 0
INTERFACE_CCD = 1 << 1
INTERFACE_FOCUSER = 1 << 3
INTERFACE_FILTER = 1 << 4

_KINDS = {"Number": "number", "Switch": "switch", "Text": "text", "Light": "light", "BLOB": "blob"}


@dataclass
class IndiProperty:
    device: str
    name: str
    kind: str  # number | switch | text | light | blob
    state: str = "Idle"  # Idle | Ok | Busy | Alert
    label: str = ""
    perm: str = "rw"
    values: Dict[str, Any] = field(default_factory=dict)
    labels: Dict[str, str] = field(default_factory=dict)  # libellé affichable de chaque élément
    # Numéro du dernier message reçu (compteur global du client) : permet de
    # distinguer la réponse à une commande d'une mise à jour antérieure.
    gen: int = 0
    # Nombre de messages reçus avec l'état Busy (le pilote a pris une commande).
    busy_seen: int = 0


@dataclass
class IndiBlob:
    device: str
    name: str
    format: str
    data: bytes
    received_at: float


def _parse_value(kind: str, text: Optional[str]) -> Any:
    text = (text or "").strip()
    if kind == "number":
        try:
            return float(text)
        except ValueError:
            return _parse_sexagesimal(text)
    if kind == "switch":
        return text == "On"
    return text


def _parse_sexagesimal(text: str) -> float:
    """INDI accepte « 12:30:00 » ou « 12 30 00 » pour les nombres."""
    parts = text.replace(":", " ").split()
    if not parts:
        return 0.0
    sign = -1.0 if parts[0].startswith("-") else 1.0
    value = 0.0
    for i, part in enumerate(parts[:3]):
        value += abs(float(part)) / (60 ** i)
    return sign * value


class IndiError(Exception):
    pass


class IndiClient:
    def __init__(self, host: str = "localhost", port: int = 7624):
        self.host = host
        self.port = port
        self._props: Dict[str, Dict[str, IndiProperty]] = {}
        self._blobs: Dict[str, IndiBlob] = {}
        self.messages: List[str] = []  # derniers messages des pilotes
        self._device_messages: Dict[str, List[str]] = {}
        self._seq = 0
        self._cond = threading.Condition()
        self._sock: Optional[socket.socket] = None
        self._reader: Optional[threading.Thread] = None
        self._send_lock = threading.Lock()
        self._reset_parser()

    # ------------------------------------------------------------------ XML

    def _reset_parser(self) -> None:
        self._parser = XMLPullParser(events=("start", "end"))
        self._parser.feed(b"<indi>")
        self._depth = 0

    def feed(self, data: bytes) -> None:
        """Analyse un morceau du flux du serveur (messages éventuellement coupés)."""
        self._parser.feed(data)
        for event, elem in self._parser.read_events():
            if event == "start":
                self._depth += 1
                if self._depth == 1:
                    self._root = elem
                continue
            self._depth -= 1
            if self._depth == 1:  # fin d'un message de premier niveau
                try:
                    self._handle(elem)
                except Exception as e:  # un message malformé ne doit pas tuer le flux
                    logger.error(f"[INDI] - Message ignoré ({elem.tag}): {e}")
                self._root.clear()  # libère le message traité

    def _handle(self, elem) -> None:
        tag = elem.tag
        device = elem.get("device")
        if tag == "delProperty":
            with self._cond:
                if device in self._props:
                    name = elem.get("name")
                    if name:
                        self._props[device].pop(name, None)
                    else:
                        del self._props[device]
                self._cond.notify_all()
            return
        if elem.get("message"):
            # Les pilotes expliquent ici leurs refus (état Alert) : on les garde au journal.
            text = f"{device or 'serveur'}: {elem.get('message')}"
            self.messages.append(text)
            del self.messages[:-50]
            if device:
                per_device = self._device_messages.setdefault(device, [])
                per_device.append(elem.get("message"))
                del per_device[:-20]
            logger.info(f"[INDI] - {text}")
        if not device:
            return
        if tag.startswith("def") and tag.endswith("Vector"):
            kind = _KINDS.get(tag[3:-6])
            if kind is None:
                return
            prop = IndiProperty(
                device=device,
                name=elem.get("name", ""),
                kind=kind,
                state=elem.get("state", "Idle"),
                label=elem.get("label", ""),
                perm=elem.get("perm", "rw"),
            )
            for child in elem:
                if kind != "blob":
                    prop.values[child.get("name")] = _parse_value(kind, child.text)
                    prop.labels[child.get("name")] = child.get("label", "")
            with self._cond:
                self._seq += 1
                prop.gen = self._seq
                self._props.setdefault(device, {})[prop.name] = prop
                self._cond.notify_all()
        elif tag.startswith("set") and tag.endswith("Vector"):
            kind = _KINDS.get(tag[3:-6])
            name = elem.get("name", "")
            # Décodage des images hors verrou : il peut durer, et la lecture d'état ne doit pas attendre.
            blobs = [self._decode_blob(device, child) for child in elem] if kind == "blob" else []
            with self._cond:
                prop = self._props.get(device, {}).get(name)
                if prop is None and kind == "blob":
                    prop = IndiProperty(device=device, name=name, kind="blob")
                    self._props.setdefault(device, {})[name] = prop
                if prop is None:
                    return
                if elem.get("state"):
                    prop.state = elem.get("state")
                    if prop.state == "Busy":
                        prop.busy_seen += 1
                for blob in blobs:
                    if blob is not None:
                        self._blobs[device] = blob
                if kind != "blob":
                    for child in elem:
                        prop.values[child.get("name")] = _parse_value(prop.kind, child.text)
                self._seq += 1
                prop.gen = self._seq
                self._cond.notify_all()

    @staticmethod
    def _decode_blob(device: str, child) -> Optional[IndiBlob]:
        if child.get("name") == "CCD2":  # puce de guidage : pas une image de la caméra principale
            return None
        fmt = child.get("format", "")
        raw = base64.b64decode(child.text or "")  # ignore déjà les retours à la ligne
        child.text = None  # libère le texte base64 sans attendre la fin du message
        if fmt.endswith(".z"):
            raw = zlib.decompress(raw)
            fmt = fmt[:-2]
        if not raw:
            return None
        return IndiBlob(device, child.get("name", ""), fmt, raw, time.monotonic())

    # ------------------------------------------------------------ état lu

    def devices(self) -> List[str]:
        with self._cond:
            return list(self._props.keys())

    def get_property(self, device: str, name: str) -> Optional[IndiProperty]:
        with self._cond:
            return self._props.get(device, {}).get(name)

    def get_value(self, device: str, name: str, element: str, default: Any = None) -> Any:
        prop = self.get_property(device, name)
        if prop is None:
            return default
        return prop.values.get(element, default)

    def interfaces(self, device: str) -> int:
        try:
            return int(self.get_value(device, "DRIVER_INFO", "DRIVER_INTERFACE", 0) or 0)
        except ValueError:
            return 0

    def device_messages(self, device: str) -> List[str]:
        """Derniers messages envoyés par ce pilote (explications de ses refus)."""
        with self._cond:
            return list(self._device_messages.get(device, []))

    def last_blob(self, device: str) -> Optional[IndiBlob]:
        with self._cond:
            return self._blobs.get(device)

    # -------------------------------------------------------------- réseau

    def connect(self, timeout: float = 5.0) -> bool:
        """Ouvre la connexion et demande toutes les propriétés. False si injoignable."""
        if self.is_connected():
            return True
        try:
            sock = socket.create_connection((self.host, self.port), timeout=timeout)
        except OSError as e:
            logger.error(f"[INDI] - Serveur {self.host}:{self.port} injoignable : {e}")
            return False
        sock.settimeout(None)
        self._forget()  # l'état d'une connexion précédente ne vaut plus rien
        self._sock = sock
        self._reset_parser()
        self._reader = threading.Thread(target=self._read_loop, name="indi-reader", daemon=True)
        self._reader.start()
        self.send('<getProperties version="1.7"/>')
        return True

    def is_connected(self) -> bool:
        return self._sock is not None

    def _forget(self) -> None:
        with self._cond:
            self._props.clear()
            self._blobs.clear()
            self._cond.notify_all()

    def _connection_lost(self) -> None:
        self._sock = None
        self._forget()

    def disconnect(self) -> None:
        sock = self._sock
        self._connection_lost()
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def _read_loop(self) -> None:
        sock = self._sock
        while sock is not None and self._sock is sock:
            try:
                data = sock.recv(1 << 20)
            except OSError:
                break
            if not data:
                break
            try:
                self.feed(data)
            except Exception as e:
                logger.error(f"[INDI] - Flux XML invalide, analyse réinitialisée : {e}")
                self._reset_parser()
        if self._sock is sock:
            self._connection_lost()
            logger.warning("[INDI] - Connexion au serveur perdue")

    def send(self, xml: str) -> None:
        if self._sock is None:
            raise IndiError("non connecté au serveur INDI")
        with self._send_lock:
            self._sock.sendall(xml.encode())

    # --------------------------------------------------------- commandes

    def wait_property(self, device: str, name: str, timeout: float = 5.0) -> Optional[IndiProperty]:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                prop = self._props.get(device, {}).get(name)
                remaining = deadline - time.monotonic()
                if prop is not None or remaining <= 0 or self._sock is None:
                    return prop
                self._cond.wait(remaining)

    def _new_vector(self, kind: str, device: str, name: str, values: Dict[str, str]) -> None:
        tag = kind.capitalize() if kind != "blob" else "BLOB"
        items = "".join(
            f"<one{tag} name={quoteattr(k)}>{escape(v)}</one{tag}>" for k, v in values.items()
        )
        self.send(f"<new{tag}Vector device={quoteattr(device)} name={quoteattr(name)}>{items}</new{tag}Vector>")

    def set_number(self, device: str, name: str, values: Dict[str, float]) -> None:
        self._new_vector("number", device, name, {k: repr(float(v)) for k, v in values.items()})

    def set_text(self, device: str, name: str, values: Dict[str, str]) -> None:
        self._new_vector("text", device, name, {k: str(v) for k, v in values.items()})

    def set_switch(self, device: str, name: str, on: List[str], off: Optional[List[str]] = None) -> None:
        """Allume les éléments `on`. Pour une règle OneOfMany, le pilote éteint les autres."""
        values = {k: "On" for k in on}
        values.update({k: "Off" for k in (off or [])})
        self._new_vector("switch", device, name, values)

    def mark(self, device: str, name: str) -> int:
        """Numéro du dernier message de la propriété (-1 si absente), à prendre avant d'envoyer."""
        prop = self.get_property(device, name)
        return prop.gen if prop else -1

    def busy_count(self, device: str, name: str) -> int:
        prop = self.get_property(device, name)
        return prop.busy_seen if prop else 0

    def wait_for(self, predicate, timeout: float) -> bool:
        """Attend que predicate() soit vrai (évalué à chaque message). False si délai ou coupure."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                if predicate():
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self._sock is None:
                    return False
                self._cond.wait(min(remaining, 1.0))

    def wait_update(
        self, device: str, name: str, since: int, timeout: float, until=None, busy_ok: bool = False
    ) -> str:
        """Attend une réponse du pilote postérieure à `since` (voir mark), hors état Busy.

        `until(prop)` ajoute une condition (valeur atteinte). `busy_ok` accepte Busy comme
        état final (TELESCOPE_TRACK_STATE reste Busy tant que la monture suit). Renvoie l'état final
        (Ok, Idle, Alert), « Timeout » ou « Disconnected ».
        """
        result = {}

        def done() -> bool:
            prop = self._props.get(device, {}).get(name)
            if prop is None or prop.gen <= since:
                return False
            settled = busy_ok or prop.state != "Busy"
            if prop.state == "Alert" or (settled and (until is None or until(prop))):
                result["state"] = prop.state
                return True
            return False

        if self.wait_for(done, timeout):
            return result["state"]
        return "Disconnected" if self._sock is None else "Timeout"

    def enable_blob(self, device: str, mode: str = "Also") -> None:
        self.send(f"<enableBLOB device={quoteattr(device)}>{mode}</enableBLOB>")

    def wait_blob(self, device: str, since: float, timeout: float, abort=None) -> Optional[IndiBlob]:
        """Remet (une seule fois) la première image reçue après `since`.

        Une image plus ancienne est jetée. `abort()` interrompt l'attente (pose refusée).
        """
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                blob = self._blobs.pop(device, None)
                if blob is not None and blob.received_at >= since:
                    return blob
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self._sock is None or (abort is not None and abort()):
                    return None
                self._cond.wait(min(remaining, 1.0))

    def connect_device(self, device: str, timeout: float = 10.0) -> bool:
        """Active le switch CONNECTION du pilote. True si l'appareil est connecté."""
        prop = self.wait_property(device, "CONNECTION", timeout=timeout)
        if prop is None:
            logger.error(f"[INDI] - Appareil « {device} » introuvable sur le serveur")
            return False
        if prop.values.get("CONNECT"):
            return True
        since = self.mark(device, "CONNECTION")
        self.set_switch(device, "CONNECTION", ["CONNECT"], ["DISCONNECT"])
        state = self.wait_update(device, "CONNECTION", since, timeout, until=lambda p: p.values.get("CONNECT"))
        connected = bool(self.get_value(device, "CONNECTION", "CONNECT")) and state in ("Ok", "Idle")
        if not connected:
            logger.error(f"[INDI] - Connexion de « {device} » refusée (état {state})")
        return connected

    def disconnect_device(self, device: str) -> None:
        if self.get_property(device, "CONNECTION") is not None:
            self.set_switch(device, "CONNECTION", ["DISCONNECT"], ["CONNECT"])
