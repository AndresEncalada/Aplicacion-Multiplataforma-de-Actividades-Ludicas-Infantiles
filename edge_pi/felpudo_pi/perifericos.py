"""
Periféricos de la Pi:
  - PuertoSerial: Arduino del peluche y/o ESP32 de luces, con autodetección y reconexión.
  - MonitorBateria: Raspi UPS Hat por I2C (equivalente a /home/pi/battery.py).

Protocolo serial
  Peluche (heredado de /home/pi/server.py, se envía tal cual): CC, NA, A1..A3, MD4, MI5, CA3, ...
  Luces (ESP32), una línea por orden:   LUZ:<PATRON>\\n
      PATRON ∈ INSTRUCCION | EXITO | FALLO | ESPERA | FIN | APAGAR
  Sensores (Arduino/ESP32 -> Pi): líneas como "TCA", "TMD" (se reenvían al backend).
"""
import glob
import threading
import time
from typing import Callable, Optional

PATRONES_LUCES = {"instruccion", "exito", "fallo", "espera", "fin", "apagar"}


class PuertoSerial:
    def __init__(self, nombre: str, puerto: str, baud: int, al_recibir: Optional[Callable[[str], None]] = None,
                 excluir: Optional[Callable[[], Optional[str]]] = None):
        self.nombre = nombre
        self.puerto_cfg = puerto  # "auto", "mock", "" o ruta (/dev/ttyUSB0)
        self.baud = baud
        self.al_recibir = al_recibir
        self.excluir = excluir  # para no tomar el puerto que ya usa el otro dispositivo
        self._conn = None
        self._lock = threading.Lock()
        self._activo = False
        self.puerto_actual: Optional[str] = None

    @property
    def simulado(self) -> bool:
        return self.puerto_cfg.lower() in ("mock", "", "none")

    @property
    def conectado(self) -> bool:
        return self._conn is not None

    def iniciar(self) -> None:
        if self.simulado:
            print(f"[Serial {self.nombre}] Modo simulado (sin hardware).")
            return
        self._activo = True
        threading.Thread(target=self._bucle, name=f"serial-{self.nombre}", daemon=True).start()

    def detener(self) -> None:
        self._activo = False
        with self._lock:
            if self._conn:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def _detectar(self) -> Optional[str]:
        if self.puerto_cfg.lower() != "auto":
            return self.puerto_cfg
        ocupado = self.excluir() if self.excluir else None
        for ruta in sorted(glob.glob("/dev/ttyUSB*")) + sorted(glob.glob("/dev/ttyACM*")):
            if ruta != ocupado:
                return ruta
        return None

    def _bucle(self) -> None:
        import serial  # pyserial

        while self._activo:
            ruta = self._detectar()
            if not ruta:
                time.sleep(2.0)
                continue
            try:
                conn = serial.Serial(ruta, self.baud, timeout=0.2)
            except Exception as exc:
                print(f"[Serial {self.nombre}] No se pudo abrir {ruta}: {exc}")
                time.sleep(2.0)
                continue
            with self._lock:
                self._conn = conn
                self.puerto_actual = ruta
            print(f"[Serial {self.nombre}] Conectado en {ruta} @ {self.baud}.")
            buffer = b""
            try:
                while self._activo:
                    datos = conn.read(64)
                    if not datos:
                        continue
                    buffer += datos
                    while b"\n" in buffer:
                        linea, buffer = buffer.split(b"\n", 1)
                        texto = linea.decode("utf-8", "ignore").strip()
                        if texto and self.al_recibir:
                            self.al_recibir(texto)
            except Exception as exc:
                print(f"[Serial {self.nombre}] Desconectado ({exc}). Reintentando...")
            with self._lock:
                try:
                    conn.close()
                except Exception:
                    pass
                self._conn = None
                self.puerto_actual = None
            time.sleep(2.0)

    def escribir(self, datos: bytes) -> bool:
        if self.simulado:
            print(f"[Serial {self.nombre} SIMULADO] -> {datos!r}")
            return True
        with self._lock:
            if self._conn is None:
                return False
            try:
                self._conn.write(datos)
                self._conn.flush()
                return True
            except Exception as exc:
                print(f"[Serial {self.nombre}] Error escribiendo: {exc}")
                return False


class Perifericos:
    """Fachada: decide por qué puerto va cada orden (peluche y luces)."""

    def __init__(self, cfg, al_sensor: Callable[[str], None]):
        self.peluche = PuertoSerial("peluche", cfg.serial_peluche, cfg.serial_baud, al_recibir=al_sensor)
        self.luces: Optional[PuertoSerial] = None
        if cfg.serial_luces:
            self.luces = PuertoSerial(
                "luces", cfg.serial_luces, cfg.serial_luces_baud, al_recibir=al_sensor,
                excluir=lambda: self.peluche.puerto_actual,
            )
            self.peluche.excluir = lambda: self.luces.puerto_actual if self.luces else None

    def iniciar(self) -> None:
        self.peluche.iniciar()
        if self.luces:
            self.luces.iniciar()

    def detener(self) -> None:
        self.peluche.detener()
        if self.luces:
            self.luces.detener()

    def enviar_peluche(self, codigo: str) -> None:
        codigo = (codigo or "").strip()
        if codigo:
            self.peluche.escribir(codigo.encode("ascii", "ignore"))

    def enviar_luces(self, patron: str) -> None:
        patron = (patron or "").strip().lower()
        if patron not in PATRONES_LUCES:
            print(f"[Luces] Patrón desconocido: {patron}")
            return
        (self.luces or self.peluche).escribir(f"LUZ:{patron.upper()}\n".encode("ascii"))

    def estado(self) -> dict:
        return {
            "peluche": self.peluche.puerto_actual or ("simulado" if self.peluche.simulado else None),
            "luces": (self.luces.puerto_actual if self.luces else "mismo puerto que el peluche"),
        }


class MonitorBateria:
    """Lee el UPS Hat (MAX17043) en I2C: registro 2 = voltaje, registro 4 = porcentaje."""

    def __init__(self, bus: int, direccion: int, al_leer: Callable[[dict], None], intervalo: float = 30.0):
        self.bus, self.direccion, self.al_leer, self.intervalo = bus, direccion, al_leer, intervalo
        self._activo = False
        self.ultima: dict = {"disponible": False}

    def iniciar(self) -> None:
        self._activo = True
        threading.Thread(target=self._bucle, name="bateria", daemon=True).start()

    def detener(self) -> None:
        self._activo = False

    def _leer(self) -> dict:
        try:
            from smbus2 import SMBus
        except ImportError:
            return {"disponible": False}
        try:
            with SMBus(self.bus) as bus:
                def palabra(reg: int) -> int:
                    v = bus.read_word_data(self.direccion, reg)
                    return ((v << 8) & 0xFF00) | (v >> 8)  # mismo "swap" que battery.py
                voltaje = palabra(2) * 1.25 / 1000 / 16
                pct = max(0, min(100, round(palabra(4) / 256)))
            return {"disponible": True, "pct": pct, "voltaje": round(voltaje, 2)}
        except Exception:
            return {"disponible": False}

    def _bucle(self) -> None:
        while self._activo:
            lectura = self._leer()
            if lectura.get("disponible"):
                if lectura["pct"] < 20:
                    print(f"[UPS] ¡Batería baja! {lectura['pct']}% ({lectura['voltaje']} V)")
                self.ultima = lectura
                self.al_leer(lectura)
            time.sleep(self.intervalo)
